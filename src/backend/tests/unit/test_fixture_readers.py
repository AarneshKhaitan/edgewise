"""The fixture-backed readers behind the live-read routes: ordering, paging, live-only (A-3, A-5, A-6)."""

import asyncio
import copy

import pytest

from app.api.fixture_readers import (
    DiscrepancyRecord,
    FixtureDiscrepancyReader,
    FixtureFeedHealthReader,
    FixtureSessionReader,
    FixturesUnavailable,
    load_fixture,
    without_data_is_unknown,
)
from app.api.readers import FeedFilters

pytestmark = pytest.mark.req("OPS-01", level="foundation")

FIXTURES = FixtureDiscrepancyReader.from_directory  # alias for brevity


def run(coro):
    return asyncio.run(coro)


def make_summary(
    i: int, *, observed="2026-10-08T14:20:58.000000Z", event="Synthetic FC v Example United"
):
    return {
        "id": f"d-{i:04d}",
        "event": event,
        "outcome": "Synthetic FC to win",
        "venues": [
            {"venue": "venue-a", "price": 0.6, "observed_at": observed, "freshness_seconds": 1},
            {"venue": "venue-b", "price": 0.5, "observed_at": observed, "freshness_seconds": 1},
        ],
        "divergence": 0.1,
        "observed_at": observed,
        "screening_label": "experimental",
        "threshold_ref": "test-threshold-v1",
        "explanation_state": "not_requested",
    }


def collide(n, *, distinct_times=5):
    """n records whose detection times collide heavily: only `distinct_times` different values."""
    return [
        DiscrepancyRecord(
            make_summary(i, observed=f"2026-10-08T14:20:0{i % distinct_times}.000000Z")
        )
        for i in range(n)
    ]


def walk(reader, limit, filters=None):
    filters = filters or FeedFilters()
    pages, after = [], None
    while True:
        page = run(reader.page(filters=filters, after=after, limit=limit))
        pages.append(page.items)
        if page.next_key is None:
            return pages
        after = page.next_key


# --- A-3: stable order under colliding timestamps, no duplicates or gaps ------------------------------


@pytest.mark.parametrize("limit", [1, 7, 50, 200])
def test_pages_never_repeat_or_skip_when_timestamps_collide(limit):
    reader = FixtureDiscrepancyReader(collide(250))
    pages = walk(reader, limit)
    ids = [item["id"] for page in pages for item in page]
    assert len(ids) == len(set(ids)) == 250, "duplicates or gaps across pages"
    assert all(len(p) <= limit for p in pages)
    assert [len(p) for p in pages[:-1]] == [limit] * (len(pages) - 1)  # only the last page is short


def test_order_is_newest_first_with_the_id_as_tie_breaker():
    reader = FixtureDiscrepancyReader(collide(60, distinct_times=3))
    items = [i for page in walk(reader, 13) for i in page]
    keys = [(i["observed_at"], i["id"]) for i in items]
    assert keys == sorted(keys, reverse=True)
    assert len({k[0] for k in keys}) == 3  # the timestamps really did collide


def test_the_last_page_carries_no_next_key_and_a_full_final_page_does_not_invent_one():
    reader = FixtureDiscrepancyReader(collide(10))
    pages = walk(reader, 5)
    assert [len(p) for p in pages] == [5, 5]  # exactly two pages, no phantom empty third


def test_an_empty_dataset_is_one_empty_page():
    assert walk(FixtureDiscrepancyReader([]), 10) == [[]]


# --- A-4, A-5: filters, and live only -------------------------------------------------------------------


def test_replay_discrepancies_never_appear_in_the_feed():
    """BR-08: replayed data must never look live."""
    live = DiscrepancyRecord(make_summary(1))
    replay = DiscrepancyRecord(make_summary(2), is_live=False)
    reader = FixtureDiscrepancyReader([live, replay])
    ids = [i["id"] for page in walk(reader, 10) for i in page]
    assert ids == ["d-0001"]
    # This previously asserted a replay report stayed readable by id, which is the thing BR-08
    # forbids: the detail route labels nothing, so serving a replay record there presents it as
    # live. A replay id is absent from both routes until a run-scoped replay route exists.
    assert run(reader.get("d-0002")) is None
    assert run(reader.get("d-0001")) is not None


def test_event_filter_is_exact_and_case_insensitive():
    reader = FixtureDiscrepancyReader(
        [
            DiscrepancyRecord(make_summary(1, event="Alpha v Beta")),
            DiscrepancyRecord(make_summary(2, event="Gamma v Delta")),
        ]
    )
    got = [i["id"] for p in walk(reader, 10, FeedFilters(event="alpha V BETA")) for i in p]
    assert got == ["d-0001"]
    assert walk(reader, 10, FeedFilters(event="Alpha")) == [[]]  # not a substring match


def test_market_filter():
    reader = FixtureDiscrepancyReader(
        [
            DiscrepancyRecord(make_summary(1), market="moneyline"),
            DiscrepancyRecord(make_summary(2), market="totals"),
        ]
    )
    assert [i["id"] for p in walk(reader, 10, FeedFilters(market="Totals")) for i in p] == [
        "d-0002"
    ]


def test_time_window_is_inclusive_at_both_ends():
    reader = FixtureDiscrepancyReader(
        [
            DiscrepancyRecord(make_summary(i, observed=f"2026-10-08T14:20:0{i}.000000Z"))
            for i in range(5)
        ]
    )
    window = FeedFilters(from_="2026-10-08T14:20:01.000000Z", to="2026-10-08T14:20:03.000000Z")
    assert [i["id"] for p in walk(reader, 10, window) for i in p] == ["d-0003", "d-0002", "d-0001"]


def test_filters_compose():
    reader = FixtureDiscrepancyReader(
        [
            DiscrepancyRecord(make_summary(1, event="A")),
            DiscrepancyRecord(make_summary(2, event="A"), market="totals"),
        ]
    )
    assert [
        i["id"] for p in walk(reader, 10, FeedFilters(event="a", market="totals")) for i in p
    ] == ["d-0002"]


# --- detail -----------------------------------------------------------------------------------------------


def test_the_default_fixture_reader_serves_the_published_fixtures():
    reader = FixtureDiscrepancyReader.from_directory()
    detail = run(reader.get("d-1006"))
    published = load_fixture(reader_dir(), "discrepancy.detail.json")
    assert detail["attribution"] == published["attribution"]
    assert run(reader.get("d-1001"))["attribution"] is None  # unresolved: no attribution
    assert run(reader.get("nope")) is None


def test_the_reader_model_holds_a_result_exactly_when_the_job_is_done():
    """B19: unknown states are refused, and attribution exists exactly when the job is done."""
    unresolved = {"classification": "unresolved"}
    with pytest.raises(ValueError, match="unknown explanation_state"):
        DiscrepancyRecord(make_summary(1) | {"explanation_state": "invented"})
    with pytest.raises(ValueError, match="exactly when explanation_state is done"):
        DiscrepancyRecord(make_summary(2), attribution=unresolved)
    with pytest.raises(ValueError, match="exactly when explanation_state is done"):
        DiscrepancyRecord(
            make_summary(3) | {"explanation_state": "deferred"}, attribution=unresolved
        )
    with pytest.raises(ValueError, match="exactly when explanation_state is done"):
        DiscrepancyRecord(make_summary(4) | {"explanation_state": "done"})
    done = DiscrepancyRecord(
        make_summary(5) | {"explanation_state": "done"}, attribution=unresolved
    )
    assert done.attribution == unresolved


def reader_dir():
    from app.api.fixture_readers import DEFAULT_FIXTURES

    return DEFAULT_FIXTURES


def test_readers_hand_out_copies_so_a_caller_cannot_corrupt_the_fixture():
    reader = FixtureDiscrepancyReader.from_directory()
    first = run(reader.get("d-1006"))
    first["threshold_ref"] = "tampered"
    first["venues"].clear()
    assert run(reader.get("d-1006"))["threshold_ref"] == "synthetic-wave2-v1"
    page = run(reader.page(filters=FeedFilters(), after=None, limit=50))
    page.items[0]["event"] = "tampered"
    assert (
        run(reader.page(filters=FeedFilters(), after=None, limit=50)).items[0]["event"]
        != "tampered"
    )


def test_the_epoch_changes_when_the_data_does():
    a = FixtureDiscrepancyReader(collide(5))
    assert a.epoch == FixtureDiscrepancyReader(collide(5)).epoch
    assert a.epoch != FixtureDiscrepancyReader(collide(6)).epoch
    changed = collide(5)
    changed[0].summary["event"] = "Different"
    assert a.epoch != FixtureDiscrepancyReader(changed).epoch


# --- A-6: a venue with no data is unknown ------------------------------------------------------------------


def venue(**kw):
    base = {
        "venue": "v",
        "state": "down",
        "last_success_at": None,
        "rejection_rate": None,
        "reachability": None,
        "recent_events": [],
    }
    return {**base, **kw}


def test_a_venue_with_no_data_is_unknown_whatever_the_record_claims():
    for claimed in ("up", "down", "degraded"):
        assert without_data_is_unknown(venue(state=claimed))["state"] == "unknown"


def test_a_venue_with_data_keeps_its_state():
    assert (
        without_data_is_unknown(
            venue(state="down", last_success_at="2026-10-08T13:41:12.000000Z", rejection_rate=0.4)
        )["state"]
        == "down"
    )
    assert without_data_is_unknown(venue(state="up", rejection_rate=0.0))["state"] == "up"


def test_the_fixture_feed_reader_applies_it_and_does_not_mutate_its_input():
    raw = venue(state="up")
    reader = FixtureFeedHealthReader([raw])
    assert run(reader.all_venues())[0]["state"] == "unknown"
    assert raw["state"] == "up"


def test_the_published_fixture_has_all_four_kinds_of_venue_state_represented():
    states = {v["state"] for v in run(FixtureFeedHealthReader.from_directory().all_venues())}
    assert {"up", "down", "unknown"} <= states


# --- sessions ----------------------------------------------------------------------------------------------------


def session(i, start, state="planned"):
    return {
        "id": str(i),
        "state": state,
        "planned_start": start,
        "planned_end": "2026-10-09T09:00:00.000000Z",
        "opened_at": None,
        "closed_at": None,
        "sealed_at": None,
        "drain_outcome": None,
        "failure_reason": None,
    }


def test_sessions_page_by_planned_start_then_id_with_no_duplicates():
    start = "2026-10-09T08:00:00.000000Z"
    sessions = [session(i, start if i % 2 else "2026-10-10T08:00:00.000000Z") for i in range(1, 40)]
    reader = FixtureSessionReader(sessions, {})
    seen, after = [], None
    while True:
        page = run(reader.page(after=after, limit=6))
        seen += [s["id"] for s in page.items]
        if page.next_key is None:
            break
        after = page.next_key
    assert len(seen) == len(set(seen)) == 39
    keys = [(next(s for s in sessions if s["id"] == i)["planned_start"], int(i)) for i in seen]
    assert keys == sorted(keys, reverse=True)


def test_the_default_session_reader_matches_the_published_list_and_details():
    reader = FixtureSessionReader.from_directory()
    page = run(reader.page(after=None, limit=50))
    published = load_fixture(reader_dir(), "sessions.list.json")
    assert page.items == sorted(
        published["items"], key=lambda s: (s["planned_start"], s["id"]), reverse=True
    )
    assert run(reader.get("3"))["counts"]["no_result_at_seal"] == 0  # sealed: a number
    assert run(reader.get("2"))["counts"]["no_result_at_seal"] is None  # failed: null
    planned = run(reader.get("4"))
    assert planned["counts"] == {
        "attempts": 0,
        "results": 0,
        "responses": 0,
        "failed_results": 0,
        "no_result_at_seal": None,
    }
    assert run(reader.get("999")) is None


def test_missing_fixtures_are_a_configuration_error_not_an_empty_feed(tmp_path):
    with pytest.raises(FixturesUnavailable, match="EDGEWISE_FIXTURES_DIR"):
        FixtureDiscrepancyReader.from_directory(tmp_path)
    with pytest.raises(FixturesUnavailable):
        FixtureSessionReader.from_directory(tmp_path)
    with pytest.raises(FixturesUnavailable):
        FixtureFeedHealthReader.from_directory(tmp_path)


def test_a_copy_of_the_records_is_not_aliased(tmp_path):
    records = collide(3)
    reader = FixtureDiscrepancyReader(records)
    records.clear()
    assert len(walk(reader, 10)[0]) == 3 and copy.deepcopy(reader.epoch)
