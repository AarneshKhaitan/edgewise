"""Reader protocols: the seam between the routes and wherever the data lives.

Wave 1 ships fixture implementations (app/api/fixture_readers.py); Wave 3 ships Postgres ones for
the discrepancy and feed-health readers, and the wave-exit unit swaps the session reader. Route
code does not change when an implementation does -- that is exit criterion C-1, not a hope.
Three rules:

  * Read-only. There is no create and no update on any reader.
  * Selected by configuration, never by environment.
  * Wired in exactly one place (app/api/deps.py).

Readers return the payload shapes of docs/api/openapi.yaml WITHOUT the ResponseMetadata, which
belongs to the response and is added by the route.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.api.pagination import Key

# Ordering is part of the contract (Record 2.1). The id is the tie-breaker.
FEED_ORDERING = "detected_at desc, id desc"
SESSION_ORDERING = "planned_start desc, id desc"


@dataclass(frozen=True)
class FeedFilters:
    event: str | None = None
    market: str | None = None
    from_: str | None = None  # normalised RFC 3339 (fixed-width UTC)
    to: str | None = None

    def as_scope(self) -> dict[str, str | None]:
        return {"event": self.event, "market": self.market, "from": self.from_, "to": self.to}


@dataclass(frozen=True)
class Page:
    items: list[dict[str, Any]] = field(default_factory=list)
    next_key: Key | None = None  # the key of the last item when more remain, else None


class DiscrepancyReader(Protocol):
    epoch: str  # identifies the dataset a cursor indexes; a replaced dataset invalidates cursors

    async def page(self, *, filters: FeedFilters, after: Key | None, limit: int) -> Page:
        """Live discrepancies only (is_live, BR-08), newest first, strictly after `after`."""
        ...

    async def get(self, discrepancy_id: str) -> dict[str, Any] | None: ...


class FeedHealthReader(Protocol):
    async def all_venues(self) -> list[dict[str, Any]]:
        """Per venue. A venue with no data is `unknown`: not `down`, not a stale `up` (BR-05)."""
        ...


class SessionReader(Protocol):
    epoch: str

    async def page(self, *, after: Key | None, limit: int) -> Page: ...

    async def get(self, session_id: str) -> dict[str, Any] | None:
        """{"session": SessionSummary, "counts": SessionCounts}."""
        ...
