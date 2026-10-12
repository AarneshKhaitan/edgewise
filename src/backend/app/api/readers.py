"""Reader protocols: the seam between the routes and wherever the data lives.

Wave 1 ships fixture implementations (app/api/fixture_readers.py); Wave 2 adds a Postgres
discrepancy reader, while feed health remains fixture-backed. Route code does not change when an
implementation does -- that is exit criterion C-1, not a hope.
Three rules:

  * Read-only. There is no create and no update on any reader.
  * Selected by configuration, never by environment.
  * Wired in exactly one place (app/api/deps.py).

Readers return the payload shapes of docs/api/openapi.yaml WITHOUT the ResponseMetadata, which
belongs to the response and is added by the route.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypedDict

from app.api.pagination import Key

# Ordering is part of the contract (Record 2.1). The id is the tie-breaker.
FEED_ORDERING = "detected_at desc, id desc"
SESSION_ORDERING = "planned_start desc, id desc"
CREATED_ORDERING = "created_at desc, id desc"  # runs and datasets (Wave 4)


class DiscrepancyItem(TypedDict):
    """One DiscrepancySummary (openapi.yaml), including the B18 episode binding (Wave 3 §8.1)."""

    id: str
    event: str
    outcome: str
    venues: list[dict[str, Any]]
    divergence: float
    observed_at: str
    screening_label: Literal["experimental"]
    threshold_ref: str
    # B19 (WAVE-04-ACCEPTANCE §8): the live explanation job's operational state
    explanation_state: Literal["not_requested", "queued", "running", "done", "failed", "deferred"]
    episode_id: str
    episode_revision: int
    episode_state: Literal["open", "closed"]
    episode_close_reason: Literal["below_threshold_three_cycles", "scope_finalized"] | None
    episode_opened_at: str
    revision_count: int
    mode: Literal["live", "replay"]


B18_FIELDS = (
    "episode_id",
    "episode_revision",
    "episode_state",
    "episode_close_reason",
    "episode_opened_at",
    "revision_count",
    "mode",
)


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


class EvaluationReader(Protocol):
    """Wave 4 MR-C: runs, their figures and the evaluation datasets. Read-only, as every reader."""

    epoch: str

    async def analyst(self, user_id: str) -> int | None:
        """The active human analyst this principal resolves to, or None (revision 2.12, 3)."""
        ...

    async def backtests(self, *, after: Key | None, limit: int) -> Page: ...

    async def backtest(self, run_id: str) -> dict[str, Any] | None:
        """{"backtest", "failure_reason", "analytics", "run_id", "manifest_ref"}."""
        ...

    async def analytics(self) -> dict[str, Any]:
        """{"figures", "run_id", "manifest_ref"}: one completed run's figures, never a merge."""
        ...

    async def datasets(self, *, after: Key | None, limit: int) -> Page: ...

    async def dataset(self, dataset_id: str) -> dict[str, Any] | None:
        """{"dataset", "cases"}."""
        ...

    async def packet(self, dataset_id: str) -> dict[str, Any] | None: ...
