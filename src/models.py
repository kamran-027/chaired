from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Listing(BaseModel):
    """Normalized listing fetched from Reddit, OLX, or another source."""

    id: str  # Canonical unique ID, e.g. "reddit:abc123" or "olx:1789234"
    source: str  # e.g. "reddit:r/navimumbai", "reddit:r/MumbaiMarketplace", "olx"
    title: str
    description: str = ""
    url: str
    author: str = ""
    location_raw: str = ""
    price_inr: Optional[int] = None
    created_at: Optional[datetime] = None
    raw_meta: dict = Field(default_factory=dict)


class FilterResult(BaseModel):
    """Outcome of deterministic pre-LLM filtering."""

    passed: bool
    reason: str
    detected_area: Optional[str] = None
    is_core_area: bool = False
    detected_price_inr: Optional[int] = None
    price_negotiable_band: bool = False
    is_bundle_post: bool = False
    preferred_brand: Optional[str] = None


HeadrestStatus = Literal["confirmed", "likely", "unknown", "missing"]
FitStatus = Literal["good", "check_photo", "poor"]


class EvaluationResult(BaseModel):
    """Structured evaluation returned by the LLM."""

    include: bool
    score: int = Field(ge=0, le=100)
    area: str
    price_display: str
    headrest_status: HeadrestStatus
    fit_6ft1: FitStatus
    brand: Optional[str] = None
    reasoning: str
    negotiation_tip: Optional[str] = None


class MatchedListing(BaseModel):
    """A listing that passed deterministic filters and LLM evaluation."""

    listing: Listing
    filter_result: FilterResult
    evaluation: EvaluationResult
    rank_score: int = 0
