from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

from src.models import Listing
from src.sources.base import ListingSource

logger = logging.getLogger(__name__)

# OLX India public relevance API endpoint (best-effort; datacenter IPs are sometimes blocked)
OLX_API_URL = "https://www.olx.in/api/relevance/v4/search"

# OLX search queries scoped to Navi Mumbai
OLX_QUERIES = [
    "ergonomic chair navi mumbai",
    "office chair navi mumbai",
    "mesh chair navi mumbai",
    "featherlite chair",
    "wakefit chair",
    "green soul chair",
    "godrej chair",
]

# OLX location ID for Navi Mumbai (4058877 is Navi Mumbai, Maharashtra)
OLX_NAVI_MUMBAI_LOCATION_ID = "4058877"


class OlxSource(ListingSource):
    """Best-effort OLX India listing fetcher. Never raises if OLX blocks requests."""

    name = "olx"

    def __init__(
        self,
        user_agent: str,
        lookback_hours: int = 48,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.user_agent = user_agent
        self.lookback_hours = lookback_hours
        self.timeout_seconds = timeout_seconds

    def fetch(self) -> list[Listing]:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self.lookback_hours)
        seen_ids: set[str] = set()
        results: list[Listing] = []

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-IN,en;q=0.9",
            "Referer": "https://www.olx.in/navi-mumbai_g4058877/q-office-chair",
        }

        blocked = False
        with httpx.Client(headers=headers, timeout=self.timeout_seconds, follow_redirects=True) as client:
            for query in OLX_QUERIES:
                if blocked:
                    break
                params = {
                    "location": OLX_NAVI_MUMBAI_LOCATION_ID,
                    "query": query,
                    "sorting": "desc-creation",
                    "lang": "en-IN",
                    "size": 25,
                }
                try:
                    resp = client.get(OLX_API_URL, params=params)
                    if resp.status_code in {403, 429, 503}:
                        logger.warning(
                            "OLX returned HTTP %s (likely datacenter IP block/rate limit); "
                            "skipping remaining OLX queries gracefully.",
                            resp.status_code,
                        )
                        blocked = True
                        break
                    resp.raise_for_status()
                    payload = resp.json()
                except Exception as exc:
                    logger.warning("OLX request failed for query '%s': %s", query, exc)
                    time.sleep(0.5)
                    continue

                for ad in payload.get("data", []) or []:
                    listing = self._parse_ad(ad, cutoff)
                    if listing and listing.id not in seen_ids:
                        seen_ids.add(listing.id)
                        results.append(listing)

                time.sleep(0.8)

        logger.info("OLX fetched %d unique recent listings (blocked=%s)", len(results), blocked)
        return results

    def _parse_ad(self, ad: dict, cutoff: datetime) -> Optional[Listing]:
        ad_id = ad.get("id")
        if not ad_id:
            return None

        created_at: Optional[datetime] = None
        created_raw = ad.get("created_at") or ad.get("display_date")
        if isinstance(created_raw, str):
            try:
                created_at = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
                if created_at < cutoff:
                    return None
            except ValueError:
                pass

        price_inr: Optional[int] = None
        price_obj = ad.get("price") or {}
        val_obj = price_obj.get("value") or {}
        raw_val = val_obj.get("raw")
        if isinstance(raw_val, (int, float)) and raw_val > 0:
            price_inr = int(raw_val)

        loc_resolved = ad.get("locations_resolved") or {}
        loc_parts = [
            loc_resolved.get("SUBLOCALITY_LEVEL_1_name", ""),
            loc_resolved.get("ADMIN_LEVEL_3_name", ""),
            loc_resolved.get("ADMIN_LEVEL_1_name", ""),
        ]
        location_raw = ", ".join(p for p in loc_parts if p).strip()

        title = (ad.get("title") or "").strip()
        description = (ad.get("description") or "").strip()
        if not title:
            return None

        slug_url = f"https://www.olx.in/item/iid-{ad_id}"
        return Listing(
            id=f"olx:{ad_id}",
            source="olx",
            title=title,
            description=description,
            url=slug_url,
            location_raw=location_raw,
            price_inr=price_inr,
            created_at=created_at,
            raw_meta={"olx_location": loc_resolved},
        )
