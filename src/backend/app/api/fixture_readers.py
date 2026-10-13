"""Fixture-backed readers used for local contract tests and configured fixture mode.

`episodes` remain later scope; discrepancies can be served from persisted detector evidence or
the published fixtures. Both readers implement the same ordering and live-only rule, so what the
routes and frontend see does not change when storage changes.

Records carry a few fields the contract does not publish (is_live, detected_at, market): the
ordering key and the live filter are properties of storage, and a fixture standing in for
storage has to have them.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.api.pagination import Key, normalise_timestamp
from app.api.readers import FeedFilters, Page

# <repo>/docs/api/fixtures, found from this file: src/backend/app/api/fixture_readers.py
DEFAULT_FIXTURES = Path(__file__).resolve().parents[4] / "docs" / "api" / "fixtures"
ID_WIDTH = 20  # shared with app.api.postgres_readers
NOMINAL_MARKET = "moneyline"  # fixtures publish no market; every record is nominally this one


class FixturesUnavailable(RuntimeError):
    """The fixture directory or a file in it is missing: a configuration error at startup."""


def load_fixture(directory: Path, name: str) -> Any:
    path = directory / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FixturesUnavailable(f"fixture {path} not found (EDGEWISE_FIXTURES_DIR)") from None


def _digest(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


EXPLANATION_STATES = ("not_requested", "queued", "running", "done", "failed", "deferred")


def _validate_discrepancy(value: dict[str, Any]) -> None:
    if value.get("screening_label") != "experimental":
        raise ValueError("Wave 2 discrepancies must be labelled experimental")
    if not isinstance(value.get("threshold_ref"), str) or not value["threshold_ref"].strip():
        raise ValueError("Wave 2 discrepancies must identify their threshold")
    if value.get("explanation_state") not in EXPLANATION_STATES:
        raise ValueError(f"unknown explanation_state {value.get('explanation_state')!r}")


# --- discrepancies ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class DiscrepancyRecord:
    summary: dict[str, Any]
    attribution: dict[str, Any] | None = None
    is_live: bool = True
    detected_at: str = ""  # normalised; defaults to the summary's observed_at
    market: str = NOMINAL_MARKET

    def __post_init__(self) -> None:
        _validate_discrepancy(self.summary)
        # B19: a result exists exactly when the job is done; a deferral is never a result
        if (self.attribution is not None) != (self.summary["explanation_state"] == "done"):
            raise ValueError("attribution is present exactly when explanation_state is done")

    @property
    def id(self) -> str:
        return self.summary["id"]

    @property
    def sort_value(self) -> str:
        return self.detected_at or normalise_timestamp(self.summary["observed_at"])

    @property
    def key(self) -> Key:
        return (self.sort_value, self.id)

    def served(self) -> dict[str, Any]:
        """The summary as published: `detected_at` (rev 2.14) is the record's own when it has one,
        else the fixture's, else -- a fixture written before 2.14 -- its observed_at."""
        summary = deepcopy(self.summary)
        summary.setdefault("detected_at", self.detected_at or summary["observed_at"])
        return summary


class FixtureDiscrepancyReader:
    def __init__(self, records: list[DiscrepancyRecord]):
        self._records = list(records)
        self.epoch = _digest(
            [[r.summary, r.attribution, r.is_live, r.detected_at] for r in records]
        )

    @classmethod
    def from_directory(cls, directory: Path | None = None) -> FixtureDiscrepancyReader:
        directory = directory or DEFAULT_FIXTURES
        page = load_fixture(directory, "discrepancies.page.json")
        detail = load_fixture(directory, "discrepancy.detail.json")
        _validate_discrepancy(detail)
        records = []
        for summary in page["items"]:
            _validate_discrepancy(summary)
            attribution = detail["attribution"] if summary["id"] == detail["id"] else None
            records.append(DiscrepancyRecord(deepcopy(summary), deepcopy(attribution)))
        return cls(records)

    def _matches(self, record: DiscrepancyRecord, filters: FeedFilters) -> bool:
        if filters.event and record.summary["event"].casefold() != filters.event.casefold():
            return False
        if filters.market and record.market.casefold() != filters.market.casefold():
            return False
        if filters.from_ and record.sort_value < filters.from_:
            return False
        return not (filters.to and record.sort_value > filters.to)

    async def page(self, *, filters: FeedFilters, after: Key | None, limit: int) -> Page:
        rows = [r for r in self._records if r.is_live and self._matches(r, filters)]  # BR-08
        rows.sort(key=lambda r: r.key, reverse=True)
        if after is not None:
            rows = [r for r in rows if r.key < after]
        chunk = rows[:limit]
        more = len(rows) > limit
        return Page([r.served() for r in chunk], chunk[-1].key if more else None)

    async def get(self, discrepancy_id: str) -> dict[str, Any] | None:
        """Live only, exactly as `page` is.

        BR-08 forbids a replayed discrepancy entering the live feed, the alert path, or being
        presented as live. The feed filtered on `is_live` while fetching by id did not, so a
        replay record was reachable through a route that labels nothing -- which is the
        prohibition, not a near miss. A run-scoped replay route arrives with the wave that
        produces runs; until then a replay id is simply absent.
        """
        for record in self._records:
            if record.id == discrepancy_id and record.is_live:  # BR-08
                return {**record.served(), "attribution": deepcopy(record.attribution)}
        return None


# --- feed health -----------------------------------------------------------------------------------------


def without_data_is_unknown(venue: dict[str, Any]) -> dict[str, Any]:
    """BR-05: a venue that has never succeeded and has no rejection rate has no data to be up or
    down on. It is `unknown` whatever the record claims."""
    venue = deepcopy(venue)
    if venue["last_success_at"] is None and venue["rejection_rate"] is None:
        venue["state"] = "unknown"
    return venue


class FixtureFeedHealthReader:
    def __init__(self, venues: list[dict[str, Any]]):
        self._venues = list(venues)

    @classmethod
    def from_directory(cls, directory: Path | None = None) -> FixtureFeedHealthReader:
        return cls(load_fixture(directory or DEFAULT_FIXTURES, "feeds.health.json")["venues"])

    async def all_venues(self) -> list[dict[str, Any]]:
        return [without_data_is_unknown(v) for v in self._venues]


# --- sessions ---------------------------------------------------------------------------------------------


def empty_counts(state: str) -> dict[str, Any]:
    return {
        "attempts": 0,
        "results": 0,
        "responses": 0,
        "failed_results": 0,
        "no_result_at_seal": 0 if state == "sealed" else None,
    }


class FixtureSessionReader:
    def __init__(self, sessions: list[dict[str, Any]], counts: dict[str, dict[str, Any]]):
        self._sessions = list(sessions)
        self._counts = counts
        self.epoch = _digest([self._sessions, counts])

    @classmethod
    def from_directory(cls, directory: Path | None = None) -> FixtureSessionReader:
        directory = directory or DEFAULT_FIXTURES
        sessions = load_fixture(directory, "sessions.list.json")["items"]
        counts = {}
        for name in ("sessions.sealed.json", "sessions.failed.json"):
            detail = load_fixture(directory, name)
            counts[detail["session"]["id"]] = detail["counts"]
        return cls(sessions, counts)

    @staticmethod
    def _key(session: dict[str, Any]) -> Key:
        # Zero-padded so string order is numeric order, exactly as the Postgres reader orders ids.
        return (normalise_timestamp(session["planned_start"]), session["id"].zfill(ID_WIDTH))

    async def page(self, *, after: Key | None, limit: int) -> Page:
        rows = sorted(self._sessions, key=self._key, reverse=True)
        if after is not None:
            rows = [s for s in rows if self._key(s) < after]
        chunk = rows[:limit]
        more = len(rows) > limit
        return Page([deepcopy(s) for s in chunk], self._key(chunk[-1]) if more else None)

    async def get(self, session_id: str) -> dict[str, Any] | None:
        for session in self._sessions:
            if session["id"] == session_id:
                counts = self._counts.get(session_id) or empty_counts(session["state"])
                return {"session": deepcopy(session), "counts": deepcopy(counts)}
        return None


# --- Wave 4 MR-C: runs, analytics and evaluation datasets ------------------------------------------

BACKTEST_FIXTURES = tuple(
    f"backtest.{state}.json"
    for state in ("queued", "running", "completed", "partial", "failed", "aborted")
)
DATASET_FIXTURES = ("evaldataset.draft.json", "evaldataset.frozen.json")


def _created_key(item: dict[str, Any]) -> Key:
    return (normalise_timestamp(item["created_at"]), item["id"].zfill(ID_WIDTH))


def _keyset_page(items: list[dict[str, Any]], after: Key | None, limit: int) -> Page:
    rows = sorted(items, key=_created_key, reverse=True)
    if after is not None:
        rows = [r for r in rows if _created_key(r) < after]
    chunk = rows[:limit]
    more = len(rows) > limit
    return Page([deepcopy(r) for r in chunk], _created_key(chunk[-1]) if more else None)


class FixtureEvaluationReader:
    """The published Wave 4 fixtures, served read-only. Every fixture principal resolves to one
    synthetic analyst: fixture mode stores nothing, so there is no analyst table to consult."""

    SYNTHETIC_ANALYST = 0

    def __init__(self, directory: Path | None = None):
        directory = directory or DEFAULT_FIXTURES
        self._runs = [load_fixture(directory, n) for n in BACKTEST_FIXTURES]
        self._run_list = load_fixture(directory, "backtests.list.json")["items"]
        self._analytics = load_fixture(directory, "analytics.ok.json")
        self._datasets = [load_fixture(directory, n) for n in DATASET_FIXTURES]
        self._dataset_list = load_fixture(directory, "evaldatasets.list.json")["items"]
        self._packet = load_fixture(directory, "evaldataset.packet.json")
        self.epoch = _digest([self._run_list, self._dataset_list])

    async def analyst(self, user_id: str) -> int | None:
        return self.SYNTHETIC_ANALYST

    async def backtests(self, *, after: Key | None, limit: int) -> Page:
        return _keyset_page(self._run_list, after, limit)

    async def backtest(self, run_id: str) -> dict[str, Any] | None:
        for run in self._runs:
            if run["backtest"]["id"] == run_id:
                return {
                    "backtest": deepcopy(run["backtest"]),
                    "failure_reason": run["failure_reason"],
                    "analytics": deepcopy(run["analytics"]),
                    "cases": deepcopy(run["cases"]),
                    "run_id": run["metadata"]["run_id"],
                    "manifest_ref": run["metadata"]["manifest_ref"],
                }
        return None

    async def analytics(self) -> dict[str, Any]:
        meta = self._analytics["metadata"]
        return {
            "figures": deepcopy(self._analytics["figures"]),
            "run_id": meta["run_id"],
            "manifest_ref": meta["manifest_ref"],
        }

    async def datasets(self, *, after: Key | None, limit: int) -> Page:
        return _keyset_page(self._dataset_list, after, limit)

    async def dataset(self, dataset_id: str) -> dict[str, Any] | None:
        for detail in self._datasets:
            if detail["dataset"]["id"] == dataset_id:
                return {"dataset": deepcopy(detail["dataset"]), "cases": deepcopy(detail["cases"])}
        return None

    async def packet(self, dataset_id: str) -> dict[str, Any] | None:
        if self._packet["dataset_id"] != dataset_id:
            return None
        return {k: deepcopy(v) for k, v in self._packet.items() if k != "metadata"}
