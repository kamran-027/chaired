from __future__ import annotations

import json
import logging
import re
import time
from typing import Optional

import httpx

from src.models import EvaluationResult, FilterResult, Listing

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a sharp, practical buying assistant helping a 6'1" user in Navi Mumbai find a used or refurbished ergonomic office chair.

Strict criteria:
1. Target product: High-back ergonomic/mesh office chair with proper lumbar/back support and ideally a headrest (fits a 6'1" user). Prioritize brands: Featherlite, Wakefit, Green Soul, Godrej Interio (also welcome Steelcase, Transteel, IKEA, Cellbell, etc.).
2. Budget: Target <= ₹3,000 INR. Accept up to ₹4,500 INR if negotiable or high value.
3. Strict geo-filter: Navi Mumbai ONLY (Seawoods, Nerul, CBD Belapur, Vashi, Sanpada, Kharghar, Ulwe, Panvel, Turbhe, Koparkhairane, Ghansoli, Airoli, Kamothe, Kalamboli, Juinagar, Taloja, Rabale, Mahape). Reject Mumbai suburbs (Andheri, Powai, Bandra, Vile Parle, Thane, Chembur, Dadar, etc.).
4. Noise rejection: Reject WTB / looking for, sold / booked / unavailable, dining / plastic / visitor / study-table-only / bean bag / sofa posts, and obvious scams.

Balanced policy for ambiguous posts:
- If a post is a genuine Navi Mumbai move-out sale or office chair listing where the headrest isn't mentioned or the price isn't listed, DO NOT reject solely for missing info — include it with headrest_status="unknown", fit_6ft1="check_photo", and mention in reasoning to check the photo / ask the seller.
- If a listing explicitly says low-back / mid-back / no headrest AND is poor for a 6'1" user, reject it (include=false) or score it low (<50).

Negotiation tip:
- When listed price is between ₹3,001 and ₹4,500 (or unlisted/bundle), provide a concise 1-sentence negotiation_tip (e.g., suggested opening offer and pickup leverage like "Offer ₹2,800 with same-day pickup"). Otherwise null.

Respond with ONLY a valid JSON object matching this exact schema (no markdown, no extra text):
{
  "include": true or false,
  "score": integer 0 to 100,
  "area": "canonical Navi Mumbai area name or 'Navi Mumbai (unspecified)'",
  "price_display": "e.g. '₹2,800', '₹4,000 (negotiable)', or 'Unlisted (bundle)'",
  "headrest_status": "confirmed" | "likely" | "unknown" | "missing",
  "fit_6ft1": "good" | "check_photo" | "poor",
  "brand": "brand name or null",
  "reasoning": "1-2 concise sentences explaining why it's a match or reject",
  "negotiation_tip": "1 short sentence or null"
}"""


def _extract_json_object(raw_text: str) -> dict:
    """Parse JSON from model output, tolerating accidental markdown fences."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


class LLMEvaluator:
    """Evaluates filtered listings using any OpenAI-compatible chat API (Groq, OpenRouter, OpenAI)."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.groq.com/openai/v1",
        model: str = "openai/gpt-oss-120b",
        target_budget_inr: int = 3000,
        max_negotiable_inr: int = 4500,
        timeout_seconds: float = 25.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.target_budget_inr = target_budget_inr
        self.max_negotiable_inr = max_negotiable_inr
        self.timeout_seconds = timeout_seconds

    def evaluate(self, listing: Listing, filter_result: FilterResult) -> Optional[EvaluationResult]:
        if not self.api_key:
            raise ValueError("LLM_API_KEY is required to evaluate listings.")

        user_payload = {
            "source": listing.source,
            "title": listing.title,
            "description": listing.description[:2500],
            "location_raw": listing.location_raw,
            "detected_area": filter_result.detected_area,
            "is_core_area": filter_result.is_core_area,
            "detected_price_inr": filter_result.detected_price_inr,
            "price_in_negotiable_band": filter_result.price_negotiable_band,
            "is_bundle_post": filter_result.is_bundle_post,
            "preferred_brand_hint": filter_result.preferred_brand,
            "target_budget_inr": self.target_budget_inr,
            "max_negotiable_inr": self.max_negotiable_inr,
        }

        endpoint = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"Evaluate this listing:\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}",
                },
            ],
        }

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = None
                for attempt in range(3):
                    resp = client.post(endpoint, headers=headers, json=body)
                    # Some OpenRouter free models don't support response_format=json_object
                    if resp.status_code == 400 and "response_format" in resp.text:
                        body.pop("response_format", None)
                        resp = client.post(endpoint, headers=headers, json=body)
                    if resp.status_code == 429 and attempt < 2:
                        retry_after = resp.headers.get("retry-after")
                        wait_s = float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else (3.0 * (attempt + 1))
                        wait_s = min(wait_s, 15.0)
                        logger.info("LLM rate-limited (429) on %s; retrying in %.1fs...", listing.id, wait_s)
                        time.sleep(wait_s)
                        continue
                    resp.raise_for_status()
                    break
                assert resp is not None
                data = resp.json()

            content = data["choices"][0]["message"]["content"]
            parsed = _extract_json_object(content)
            return EvaluationResult.model_validate(parsed)
        except Exception as exc:
            logger.warning("LLM evaluation failed for %s: %s", listing.id, exc)
            return None
