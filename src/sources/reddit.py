from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

from src.models import Listing
from src.sources.base import ListingSource

logger = logging.getLogger(__name__)

SEARCH_QUERIES = [
    "chair",
    "ergonomic",
    "featherlite OR wakefit OR greensoul OR \"green soul\" OR godrej",
    "\"move out\" OR \"moving out\"",
]


class RedditSource(ListingSource):
    """Fetches recent posts from target subreddits using Reddit's public JSON API."""

    name = "reddit"

    def __init__(
        self,
        subreddits: list[str],
        user_agent: str,
        lookback_hours: int = 48,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.subreddits = subreddits
        self.user_agent = user_agent
        self.lookback_hours = lookback_hours
        self.timeout_seconds = timeout_seconds

    def fetch(self) -> list[Listing]:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self.lookback_hours)
        seen_ids: set[str] = set()
        results: list[Listing] = []

        headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json",
        }

        with httpx.Client(headers=headers, timeout=self.timeout_seconds, follow_redirects=True) as client:
            for sub in self.subreddits:
                # 1. Recent posts feed (catches vague titles like "leaving city")
                new_url = f"https://www.reddit.com/r/{sub}/new.json"
                self._collect(
                    client,
                    url=new_url,
                    params={"limit": 50},
                    subreddit=sub,
                    cutoff=cutoff,
                    seen_ids=seen_ids,
                    results=results,
                )
                time.sleep(0.6)

                # 2. Targeted search queries within the past week
                search_url = f"https://www.reddit.com/r/{sub}/search.json"
                for query in SEARCH_QUERIES:
                    self._collect(
                        client,
                        url=search_url,
                        params={
                            "q": query,
                            "restrict_sr": "on",
                            "sort": "new",
                            "t": "week",
                            "limit": 25,
                        },
                        subreddit=sub,
                        cutoff=cutoff,
                        seen_ids=seen_ids,
                        results=results,
                    )
                    time.sleep(0.6)

        logger.info("Reddit fetched %d unique recent posts across %s", len(results), self.subreddits)
        return results

    def _collect(
        self,
        client: httpx.Client,
        url: str,
        params: dict,
        subreddit: str,
        cutoff: datetime,
        seen_ids: set[str],
        results: list[Listing],
    ) -> None:
        try:
            resp = client.get(url, params=params)
            if resp.status_code == 429:
                logger.warning("Reddit rate-limited on %s; skipping query", url)
                return
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            logger.warning("Reddit request failed for %s (%s): %s", url, params.get("q", "new"), exc)
            return

        children = payload.get("data", {}).get("children", [])
        for item in children:
            data = item.get("data") or {}
            post_id = data.get("id")
            if not post_id:
                continue
            canonical_id = f"reddit:{post_id}"
            if canonical_id in seen_ids:
                continue

            created_ts = data.get("created_utc")
            created_at: Optional[datetime] = None
            if created_ts is not None:
                created_at = datetime.fromtimestamp(float(created_ts), tz=timezone.utc)
                if created_at < cutoff:
                    continue

            permalink = data.get("permalink", "")
            full_url = f"https://www.reddit.com{permalink}" if permalink else data.get("url", "")
            if not full_url:
                continue

            flair = (data.get("link_flair_text") or "").strip()
            title = (data.get("title") or "").strip()
            if flair:
                title_display = f"[{flair}] {title}" if flair.lower() not in title.lower() else title
            else:
                title_display = title

            seen_ids.add(canonical_id)
            results.append(
                Listing(
                    id=canonical_id,
                    source=f"reddit:r/{subreddit}",
                    title=title_display,
                    description=(data.get("selftext") or "").strip(),
                    url=full_url,
                    author=data.get("author", ""),
                    location_raw=flair,
                    created_at=created_at,
                    raw_meta={
                        "subreddit": subreddit,
                        "flair": flair,
                        "score": data.get("score"),
                        "num_comments": data.get("num_comments"),
                    },
                )
            )
