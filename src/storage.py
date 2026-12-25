from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.models import Listing


def normalize_url(url: str) -> str:
    """Strip tracking query params and trailing slashes for stable deduplication."""
    parts = urlsplit(url.strip())
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in {"ref", "source"}
    ]
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(kept_params), ""))


def compute_fingerprint(listing: Listing) -> str:
    """Hash normalized source+title so identical reposts are deduplicated."""
    normalized_title = " ".join(listing.title.lower().split())
    payload = f"{listing.source.lower()}|{normalized_title}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


class SeenStore:
    """Lightweight SQLite store for persistent deduplication across cron runs."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        parent = Path(db_path).parent
        if str(parent) and str(parent) != ".":
            parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seen_listings (
                    listing_id   TEXT PRIMARY KEY,
                    url_norm     TEXT NOT NULL,
                    fingerprint  TEXT NOT NULL,
                    source       TEXT NOT NULL,
                    title        TEXT NOT NULL,
                    decision     TEXT NOT NULL,
                    reason       TEXT DEFAULT '',
                    score        INTEGER,
                    first_seen_at TEXT NOT NULL,
                    notified_at  TEXT
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_seen_url ON seen_listings (url_norm)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_seen_fp ON seen_listings (fingerprint)"
            )

    def has_seen(self, listing: Listing) -> bool:
        url_norm = normalize_url(listing.url)
        fp = compute_fingerprint(listing)
        cur = self._conn.execute(
            """
            SELECT 1 FROM seen_listings
            WHERE listing_id = ? OR url_norm = ? OR fingerprint = ?
            LIMIT 1
            """,
            (listing.id, url_norm, fp),
        )
        return cur.fetchone() is not None

    def record(
        self,
        listing: Listing,
        decision: str,
        reason: str = "",
        score: Optional[int] = None,
        notified: bool = False,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        notified_iso = now_iso if notified else None
        url_norm = normalize_url(listing.url)
        fp = compute_fingerprint(listing)
        with self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO seen_listings (
                    listing_id, url_norm, fingerprint, source, title,
                    decision, reason, score, first_seen_at, notified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    listing.id,
                    url_norm,
                    fp,
                    listing.source,
                    listing.title,
                    decision,
                    reason,
                    score,
                    now_iso,
                    notified_iso,
                ),
            )

    def close(self) -> None:
        self._conn.close()
