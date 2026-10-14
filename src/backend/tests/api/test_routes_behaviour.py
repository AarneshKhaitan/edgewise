"""Pagination, filters, live-only and the fail-closed boundary through the real routes (A-3 to A-6, A-10)."""

import pytest

from app.api.app import create_app
from app.api.fixture_readers import DiscrepancyRecord, FixtureDiscrepancyReader
from tests.api.conftest import TokenVerifier, bearer, make_client
from tests.support.contract import assert_conforms

pytestmark = pytest.mark.req("SEC-07", "PROC-04", "OPS-01", level="foundation")


def summary(i, *, observed="2026-10-08T14:20:00.000000Z", event="Alpha v Beta", mode="live"):
    return {
        "id": f"d-{i:04d}",
        "event": event,
        "outcome": "Alpha to win",
        "venues": [
            {"venue": "venue-a", "price": 0.6, "observed_at": observed, "freshness_seconds": 1},
            {"venue": "venue-b", "price": 0.5, "observed_at": observed, "freshness_seconds": 1},
        ],
        "divergence": 0.1,
        "observed_at": observed,
        "screening_label": "experimental",
        "threshold_ref": "test-threshold-v1",
        "explanation_state": "not_requested",
        "episode_id": f"e-{i:04d}",
        "episode_revision": 1,
        "episode_state": "open",
        "episode_close_reason": None,
        "episode_opened_at": observed,
        "revision_count": 1,
        "mode": mode,
        "origin": "live",
    }


def many(n, *, distinct=4, **kw):
    return [
        DiscrepancyRecord(summary(i, observed=f"2026-10-08T14:20:0{i % distinct}.000000Z", **kw))
        for i in range(n)
    ]


def feed_client(records):
    return make_client(discrepancies=FixtureDiscrepancyReader(records))


def walk(client, query="", limit=7):
    ids, url = [], f"/api/discrepancies?limit={limit}{query}"
    while True:
        response = client.get(url)
        assert response.status_code == 200, response.text
        assert_conforms("get", "/api/discrepancies", response)
        body = response.json()
        ids += [i["id"] for i in body["items"]]
        if body["next_cursor"] is None:
            return ids
        url = f"/api/discrepancies?limit={limit}&cursor={body['next_cursor']}{query}"


# --- A-3: cursor pagination through the route -------------------------------------------------------


def test_pages_cover_every_row_once_in_a_stable_order_when_timestamps_collide():
    client = feed_client(many(120))
    first, second = walk(client), walk(client)
    assert first == second, "order must be stable between walks"
    assert len(first) == len(set(first)) == 120


def test_a_full_walk_matches_the_ordering_the_contract_states():
    ids = walk(feed_client(many(40, distinct=3)), limit=9)
    items = {r.summary["id"]: r.summary for r in many(40, distinct=3)}
    keys = [(items[i]["observed_at"], i) for i in ids]
    assert keys == sorted(keys, reverse=True)


def test_the_cursor_is_opaque():
    body = feed_client(many(10)).get("/api/discrepancies?limit=3").json()
    cursor = body["next_cursor"]
    assert cursor and "d-" not in cursor and "2026" not in cursor


def test_a_limit_above_the_maximum_is_rejected_not_clamped():
    client = feed_client(many(300))
    response = client.get("/api/discrepancies?limit=201")
    assert response.status_code == 422 and response.json()["error"]["code"] == "limit_too_large"
    assert len(client.get("/api/discrepancies?limit=200").json()["items"]) == 200
    assert len(client.get("/api/discrepancies").json()["items"]) == 50  # the default


@pytest.mark.parametrize("bad", ["0", "-1", "abc", ""])
def test_a_nonsensical_limit_is_a_validation_failure(bad):
    response = feed_client(many(5)).get(f"/api/discrepancies?limit={bad}")
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_failed"


def test_a_cursor_presented_with_changed_filters_is_invalid_not_honoured():
    client = feed_client(many(30, event="Alpha v Beta"))
    cursor = client.get("/api/discrepancies?limit=5&event=Alpha v Beta").json()["next_cursor"]
    changed = client.get(f"/api/discrepancies?limit=5&event=Other&cursor={cursor}")
    assert changed.status_code == 422 and changed.json()["error"]["code"] == "invalid_cursor"
    unfiltered = client.get(f"/api/discrepancies?limit=5&cursor={cursor}")
    assert unfiltered.json()["error"]["code"] == "invalid_cursor"
    same = client.get(f"/api/discrepancies?limit=5&event=Alpha v Beta&cursor={cursor}")
    assert same.status_code == 200


def test_a_stale_cursor_is_invalid_never_an_empty_page():
    cursor = feed_client(many(30)).get("/api/discrepancies?limit=5").json()["next_cursor"]
    replaced = feed_client(many(31))  # the data the cursor indexed has been replaced
    response = replaced.get(f"/api/discrepancies?limit=5&cursor={cursor}")
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_cursor"


@pytest.mark.parametrize("junk", ["garbage", "e30", "AAAA", "%00", "x" * 500])
def test_malformed_cursors_are_invalid(junk):
    response = feed_client(many(5)).get(f"/api/discrepancies?cursor={junk}")
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_cursor"


def test_a_cursor_from_one_listing_does_not_work_on_another():
    client = make_client()
    feed = feed_client(many(30)).get("/api/discrepancies?limit=5").json()["next_cursor"]
    assert client.get(f"/api/sessions?cursor={feed}").json()["error"]["code"] == "invalid_cursor"


def test_session_pages_cover_every_session_once():
    from app.api.fixture_readers import FixtureSessionReader

    sessions = [
        {
            "id": str(i),
            "state": "planned",
            "planned_start": "2026-11-01T08:00:00.000000Z",
            "planned_end": "2026-11-01T09:00:00.000000Z",
            "opened_at": None,
            "closed_at": None,
            "sealed_at": None,
            "drain_outcome": None,
            "failure_reason": None,
            "origin": "live",
        }
        for i in range(25)
    ]
    client = make_client(sessions=FixtureSessionReader(sessions, {}))
    ids, url = [], "/api/sessions?limit=4"
    while True:
        body = client.get(url).json()
        ids += [s["id"] for s in body["items"]]
        if not body["next_cursor"]:
            break
        url = f"/api/sessions?limit=4&cursor={body['next_cursor']}"
    assert len(ids) == len(set(ids)) == 25
    assert ids == sorted(ids, key=int, reverse=True)  # same start time: the numeric id breaks ties


# --- A-4, A-5, A-6 ----------------------------------------------------------------------------------------------


def test_an_unknown_filter_is_a_client_error_not_silently_ignored():
    for url in (
        "/api/discrepancies?sport=football",
        "/api/sessions?event=x",
        "/api/feeds/health?venue=a",
        "/api/me?x=1",
        "/api/discrepancies/d-1006?x=1",
    ):
        response = make_client().get(url)
        assert (
            response.status_code == 422 and response.json()["error"]["code"] == "unknown_filter"
        ), url


def test_filters_narrow_the_feed():
    client = feed_client(
        [
            DiscrepancyRecord(summary(1, event="Alpha v Beta")),
            DiscrepancyRecord(summary(2, event="Gamma v Delta")),
        ]
    )
    assert [
        i["id"] for i in client.get("/api/discrepancies?event=gamma v delta").json()["items"]
    ] == ["d-0002"]
    assert client.get("/api/discrepancies?event=nobody").json()["items"] == []


def test_time_window_filters_and_their_validation():
    client = feed_client(
        [DiscrepancyRecord(summary(i, observed=f"2026-10-08T14:20:0{i}.000000Z")) for i in range(5)]
    )
    window = client.get("/api/discrepancies?from=2026-10-08T14:20:01Z&to=2026-10-08T14:20:02Z")
    assert [i["id"] for i in window.json()["items"]] == ["d-0002", "d-0001"]
    for bad in (
        "from=yesterday",
        "to=2026-10-08",
        "from=2026-10-09T00:00:00Z&to=2026-10-08T00:00:00Z",
        "event=",
    ):
        response = client.get(f"/api/discrepancies?{bad}")
        assert (
            response.status_code == 422 and response.json()["error"]["code"] == "validation_failed"
        ), bad


def test_replay_discrepancies_never_appear_in_the_live_feed():
    """BR-08: the feed is live only, and a replay is never paginated into it."""
    live = [DiscrepancyRecord(summary(i)) for i in range(5)]
    replay = [DiscrepancyRecord(summary(100 + i, mode="replay"), is_live=False) for i in range(5)]
    ids = walk(feed_client(live + replay), limit=2)
    assert sorted(ids) == sorted(r.summary["id"] for r in live)
    assert not any(i.startswith("d-01") for i in ids)


def test_a_venue_with_no_data_is_reported_unknown_through_the_route():
    from app.api.fixture_readers import FixtureFeedHealthReader

    venue = {
        "venue": "v",
        "state": "up",
        "last_success_at": None,
        "rejection_rate": None,
        "reachability": None,
        "recent_events": [],
    }
    client = make_client(feed_health=FixtureFeedHealthReader([venue]))
    response = client.get("/api/feeds/health")
    assert response.json()["venues"][0]["state"] == "unknown"
    assert_conforms("get", "/api/feeds/health", response)


# --- A-10: the boundary fails closed -------------------------------------------------------------------------------

PROTECTED = [
    "/api/discrepancies",
    "/api/discrepancies/d-1006",
    "/api/feeds/health",
    "/api/sessions",
    "/api/sessions/3",
    "/api/me",
    "/api/analytics",
    "/api/backtests",
    "/api/prefs",
    "/api/config",
    "/api/eval-datasets",
    "/api/exports/1.csv",
]


@pytest.mark.parametrize("url", PROTECTED)
def test_required_with_no_verifier_answers_501_never_200(url):
    response = make_client(auth="required").get(url)
    assert response.status_code == 501 and response.json()["error"]["code"] == "not_implemented"


def test_the_default_configuration_is_the_closed_one(monkeypatch):
    for var in ("EDGEWISE_AUTH_MODE", "EDGEWISE_ENVIRONMENT", "EDGEWISE_DEV_IDENTITY"):
        monkeypatch.delenv(var, raising=False)
    # This assertion is about model defaults, not a developer's ignored local .env.
    import app.api.app as api_module
    from app.core.config import Settings

    monkeypatch.setattr(api_module, "load_settings", lambda: Settings(_env_file=None))
    from fastapi.testclient import TestClient

    client = TestClient(create_app(probes=[]))
    assert client.get("/api/sessions").status_code == 501
    assert client.get("/health").status_code == 200  # liveness stays open by design


def test_disabled_serves_in_development():
    assert make_client(auth="disabled").get("/api/sessions").status_code == 200


def test_startup_refuses_disabled_outside_development(monkeypatch):
    monkeypatch.setenv("EDGEWISE_AUTH_MODE", "disabled")
    monkeypatch.setenv("EDGEWISE_ENVIRONMENT", "production")
    monkeypatch.setenv("EDGEWISE_DATABASE_URL", "postgresql://u:p@db/x")
    monkeypatch.setenv("EDGEWISE_REDIS_URL", "redis://r:6379/0")
    with pytest.raises(ValueError, match="development only"):
        create_app()


@pytest.mark.parametrize("url", ["/health", "/ready"])
def test_health_and_readiness_stay_unauthenticated(url):
    response = make_client(auth="required").get(url)
    assert response.status_code in (200, 503)  # /ready has no probes here; never 401 or 501


def test_a_forged_or_absent_token_is_401_and_a_valid_one_is_served():
    client = make_client(auth="required", verifier=TokenVerifier())
    assert client.get("/api/sessions").status_code == 401
    assert client.get("/api/sessions", headers=bearer("forged")).status_code == 401
    assert (
        client.get("/api/sessions", headers={"Authorization": "Basic analyst"}).status_code == 401
    )
    assert client.get("/api/sessions", headers=bearer("analyst")).status_code == 200


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/api/config"),
        ("put", "/api/config"),
    ],
)
def test_privileged_operations_are_forbidden_to_a_plain_analyst_and_501_to_an_admin(method, url):
    """Wave 4 implements the dataset operations (tests/api/test_evaluation_routes.py); the two
    privileged configuration operations remain contract-only."""
    client = make_client(auth="required", verifier=TokenVerifier())
    plain = getattr(client, method)(url, headers=bearer("analyst"))
    assert plain.status_code == 403 and plain.json()["error"]["code"] == "forbidden"
    admin = getattr(client, method)(url, headers=bearer("admin"))
    assert admin.status_code == 501 and admin.json()["error"]["code"] == "not_implemented"


def test_a_forbidden_response_does_not_reveal_whether_the_resource_exists():
    client = make_client(auth="required", verifier=TokenVerifier())
    real = client.get("/api/eval-datasets/ds-2", headers=bearer("analyst"))
    absent = client.get("/api/eval-datasets/ds-nonexistent", headers=bearer("analyst"))
    assert real.status_code == absent.status_code == 403
    assert real.json()["error"]["message"] == absent.json()["error"]["message"]


def test_a_write_to_a_contract_only_route_changes_nothing_and_says_so():
    client = make_client(auth="disabled", identity="privileged")
    before = client.get("/api/sessions").json()
    for method, url in (
        ("put", "/api/prefs"),
        ("put", "/api/config"),
    ):
        response = getattr(client, method)(url, json={"anything": 1})
        assert response.status_code == 501 and response.json()["error"]["code"] == "not_implemented"
    assert client.get("/api/sessions").json()["items"] == before["items"]
