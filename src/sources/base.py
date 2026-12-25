from __future__ import annotations

from abc import ABC, abstractmethod

from src.models import Listing


class ListingSource(ABC):
    """Abstract base class for marketplace listing sources."""

    name: str

    @abstractmethod
    def fetch(self) -> list[Listing]:
        """Fetch recent candidate listings. Must never crash the whole run on partial errors."""
        raise NotImplementedError
