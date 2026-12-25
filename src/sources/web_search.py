from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from typing import Optional

import httpx

from src.models import Listing
from src.sources.base import ListingSource
from src.storage import normalize_url

logger = logging.getLogger(__name__)

TAVILY_API_URL = "https://api.tavily.com/search"
SERPER_API_URL = "https://google.serper.dev/search"

# 4 compact daily queries (~120 calls/month — well inside Tavily's 1,000/mo free tier)
DEFAULT_QUERIES = [
    {
        "query": 'site:reddit.com/r/navimumbai (chair OR ergonomic OR featherlite OR wakefit OR "move out")',
        "domains": ["reddit.com"],
    },
    {
        "query": (
            'site:reddit.com/r/MumbaiMarketplace (chair OR ergonomic OR featherlite OR wakefit) '
            '("navi mumbai" OR seawoods OR nerul OR belapur OR vashi OR sanpada OR kharghar '
            'OR ulwe OR panvel OR airoli OR ghansoli OR turbhe OR koparkhairane)'
        ),
        "domains": ["reddit.com"],
    },
    {
        "query": 'site:olx.in ("office chair" OR "ergonomic chair" OR "mesh chair") "navi mumbai"',
        "domains": ["olx.in"],
    },
    {
        "query": 'site:olx.in (featherlite OR wakefit OR "green soul" OR godrej) chair "navi mumbai"',
        "domains": ["olx.in"],
    },
]

REDDIT_ID_RE = re.compile(r"/comments/([a-z0-9]+)/", re.IGNORECASE)
REDDIT_SUB_RE = re.compile(r"reddit\.com/r/([^/]+)", re.IGNORECASE)
OLX_ID_RE = re.compile(r"iid-(\d+)", re.IGNORECASE)


def _infer_id_and_source(url: str) -> tuple[str, str]:
    lower = url.lower()
    if "reddit.com" in lower:
        sub_match = REDDIT_SUB_RE.search(url)
        source = f"reddit:r/{sub_match.group(1)}" if sub_match else "reddit"
        id_match = REDDIT_ID_RE.search(url)
        if id_match:
            return f"reddit:{id_match.group(1)}", source
        digest = hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()[:16]
        return f"reddit:{digest}", source

    if "olx.in" in lower:
        id_match = OLX_ID_RE.search(url)
        if id_match:
            return f"olx:{id_match.group(1)}", "olx"
        digest = hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()[:16]
        return f"olx:{digest}", "olx"

    digest = hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()[:16]
    return f"web:{digest}", "web"


class WebSearchSource(ListingSource):
    """Finds indexed Reddit & OLX listings via Tavily or Serper API (zero datacenter 403s)."""

    name = "web_search"

    def __init__(
        self,
        api_key: str,
        provider: str = "tavily",
        days: int = 7,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.api_key = api_key
        self.provider = provider.lower().strip()
        self.days = days
        self.timeout_seconds = timeout_seconds

    def fetch(self) -> list[Listing]:
        if not self.api_key:
            logger.warning("WEB_SEARCH_API_KEY not set; skipping web search source.")
            return []

        seen_ids: set[str] = set()
        results: list[Listing] = []

        with httpx.Client(timeout=self.timeout_seconds) as client:
            for item in DEFAULT_QUERIES:
                query = item["query"]
                domains = item["domains"]
                try:
                    if self.provider == "serper":
                        batch = self._search_serper(client, query)
                    else:
                        batch = self._search_tavily(client, query, domains)
                except Exception as exc:
                    logger.warning("Web search (%s) failed for query '%s': %s", self.provider, query, exc)
                    continue

                for listing in batch:
                    if listing.id not in seen_ids:
                        seen_ids.add(listing.id)
                        results.append(listing)

        logger.info(
            "WebSearch (%s) fetched %d unique listings across %d queries",
            self.provider,
            len(results),
            len(DEFAULT_QUERIES),
        )
        return results

    def _search_tavily(self, client: httpx.Client, query: str, domains: list[str]) -> list[Listing]:
        payload = {
            "api_key": self.api_key,
            "query": query,
            "search_depth": "basic",
            "topic": "general",
            "days": self.days,
            "max_results": 10,
            "include_domains": domains,
        }
        resp = client.post(TAVILY_API_URL, json=payload)
        resp.raise_for_status()
        data = resp.json()

        listings: list[Listing] = []
        for hit in data.get("results", []) or []:
            url = (hit.get("url") or "").strip()
            title = (hit.get("title") or "").strip()
            content = (hit.get("content") or "").strip()
            if not url or not title:
                continue

            canonical_id, source = _infer_id_and_source(url)
            created_at: Optional[datetime] = None
            pub_raw = hit.get("published_date")
            if isinstance(pub_raw, str) and pub_raw.strip():
                try:
                    created_at = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
                    if created_at.tzinfo is None:
                        created_at = created_at.replace(tzinfo=timezone.utc)
                except ValueError:
                    pass

            listings.append(
                Listing(
                    id=canonical_id,
                    source=source,
                    title=title,
                    description=content,
                    url=url,
                    created_at=created_at,
                    raw_meta={"provider": "tavily", "query": query},
                )
            )
        return listings

    def _search_serper(self, client: httpx.Client, query: str) -> list[Listing]:
        headers = {
            "X-API-KEY": self.api_key,
            "Content-Type": "application/json",
        }
        tbs = "qdr:d" if self.days <= 1 else ("qdr:w" if self.days <= 7 else "qdr:m")
        payload = {
            "q": query,
            "gl": "in",
            "hl": "en",
            "tbs": tbs,
            "num": 10,
        }
        resp = client.post(SERPER_API_URL, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()

        listings: list[Listing] = []
        for hit in data.get("organic", []) or []:
            url = (hit.get("link") or "").strip()
            title = (hit.get("title") or "").strip()
            snippet = (hit.get("snippet") or "").strip()
            if not url or not title:
                continue

            canonical_id, source = _infer_id_and_source(url)
            listings.append(
                Listing(
                    id=canonical_id,
                    source=source,
                    title=title,
                    description=snippet,
                    url=url,
                    raw_meta={"provider": "serper", "query": query, "date": hit.get("date")},
                )
            )
        return listings
