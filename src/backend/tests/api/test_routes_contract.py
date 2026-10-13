"""Every implemented route against the contract (A-1, A-2, A-3b, A-3c, A-7, A-8).

The expected shapes come from docs/api/openapi.yaml, not from the implementation: a route that
drifts from the contract fails here even if its own code agrees with itself. SEC-07 and PROC-04
stay at foundation (Record section 8): the boundary is real, Clerk is Phase 10.
"""

import pytest

from app.api.fixture_readers import (
    DiscrepancyRecord,
    FixtureDiscrepancyReader,
    FixtureSessionReader,
)
from app.api.routers.contract_only import CONTRACT_ONLY
from tests.api.conftest import (
    BrokenReader,
    TokenVerifier,
    bearer,
    fixture,
    make_client,
)
from tests.support.contract import assert_conforms, documented_statuses, operations, problems

pytestmark = pytest.mark.req("SEC-07", "PROC-04", "OPS-01", level="foundation")

LIVE_READ = [
    ("get", "/api/discrepancies", "/api/discrepancies"),
    ("get", "/api/discrepancies/{id}", "/api/discrepancies/d-1006"),
    ("get", "/api/feeds/health", "/api/feeds/health"),
    ("get", "/api/sessions", "/api/sessions"),
    ("get", "/api/sessions/{id}", "/api/sessions/3"),
    ("get", "/api/me", "/api/me"),
]
HEALTH = [("get", "/health"), ("get", "/ready")]
# Wave 4 MR-C (record §8.1): the nine evaluation operations, tested in test_evaluation_routes.py.
EVALUATION_OPERATIONS = {
    ("get", "/api/backtests"),
    ("post", "/api/backtests"),
    ("get", "/api/backtests/{id}"),
    ("get", "/api/analytics"),
    ("get", "/api/eval-datasets"),
    ("post", "/api/eval-datasets"),
    ("get", "/api/eval-datasets/{id}"),
    ("post", "/api/eval-datasets/{id}/freeze"),
    ("get", "/api/eval-datasets/{id}/packet"),
    ("get", "/api/capture-requests"),
    ("post", "/api/capture-requests"),
}


# --- the contract and the implementation cover the same 22 operations -----------------------------------


def test_implemented_routes_plus_contract_only_stubs_are_exactly_the_contract():
    paths = make_client().app.openapi()["paths"]  # what the app actually serves
    served = {
        (method, path)
        for path, item in paths.items()
        if path.startswith("/api/")
        for method in item
        if method in {"get", "post", "put"}
    }
    implemented = {(m, p) for m, p, _ in LIVE_READ} | EVALUATION_OPERATIONS
    stubs = {(m.lower(), p) for m, p, _, _ in CONTRACT_ONLY}
    assert implemented.isdisjoint(stubs)
    assert served == implemented | stubs
    assert served | {(m, p) for m, p in HEALTH} == set(operations())


# --- A-1: each documented status is producible, and conforms ---------------------------------------------


def _secured():
    return make_client(auth="required", verifier=TokenVerifier())


def _scenarios():
    """(method, spec path, status) -> a callable producing that response from a real condition."""
    out = {}
    ok = make_client()
    out[("get", "/api/discrepancies", "200")] = lambda: ok.get("/api/discrepancies")
    out[("get", "/api/discrepancies", "422")] = lambda: ok.get("/api/discrepancies?limit=201")
    out[("get", "/api/discrepancies/{id}", "200")] = lambda: ok.get("/api/discrepancies/d-1006")
    out[("get", "/api/discrepancies/{id}", "404")] = lambda: ok.get("/api/discrepancies/nope")
    out[("get", "/api/feeds/health", "200")] = lambda: ok.get("/api/feeds/health")
    out[("get", "/api/sessions", "200")] = lambda: ok.get("/api/sessions")
    out[("get", "/api/sessions", "422")] = lambda: ok.get("/api/sessions?cursor=garbage")
    out[("get", "/api/sessions/{id}", "200")] = lambda: ok.get("/api/sessions/3")
    out[("get", "/api/sessions/{id}", "404")] = lambda: ok.get("/api/sessions/999")
    out[("get", "/api/me", "200")] = lambda: ok.get("/api/me")

    for method, spec_path, url in LIVE_READ:
        sec, unconf = _secured(), make_client(auth="required")
        out[(method, spec_path, "401")] = lambda c=sec, u=url: c.get(u)
        if spec_path != "/api/me":  # /api/me answers 200 "pending"; it documents no 403
            out[(method, spec_path, "403")] = lambda c=sec, u=url: c.get(
                u, headers=bearer("pending")
            )
        out[(method, spec_path, "501")] = lambda c=unconf, u=url: c.get(u)
        broken = {
            "/api/discrepancies": {"discrepancies": BrokenReader()},
            "/api/discrepancies/{id}": {"discrepancies": BrokenReader()},
            "/api/feeds/health": {"feed_health": BrokenReader()},
            "/api/sessions": {"sessions": BrokenReader()},
            "/api/sessions/{id}": {"sessions": BrokenReader()},
        }.get(spec_path)
        if broken:
            c503 = make_client(**broken)
            out[(method, spec_path, "503")] = lambda c=c503, u=url: c.get(u)
    # /api/me needs no storage, so it has no 503; every other documented status is covered above.
    return out


SCENARIOS = _scenarios()


@pytest.mark.parametrize(("method", "spec_path", "url"), LIVE_READ, ids=[r[1] for r in LIVE_READ])
def test_every_documented_status_of_an_implemented_route_is_covered_by_a_scenario(
    method, spec_path, url
):
    documented = documented_statuses(method, spec_path)
    covered = {status for (m, p, status) in SCENARIOS if (m, p) == (method, spec_path)}
    # /api/me no longer documents 403: a pending principal is answered 200 "pending", which is how
    # it learns its own state, so nothing could produce one and the response was removed from the
    # contract. 503 remains a documented gap because identity needs no storage until Phase 10.
    expected_gap = {"503"} if spec_path == "/api/me" else set()
    assert documented - covered == expected_gap, (
        f"undocumented or untested statuses for {spec_path}"
    )
    assert covered <= documented, f"{spec_path} scenario produces an undocumented status"


@pytest.mark.parametrize(("key"), sorted(SCENARIOS), ids=lambda k: f"{k[1]}-{k[2]}")
def test_each_scenario_yields_its_status_and_conforms_to_the_contract(key):
    method, spec_path, status = key
    response = SCENARIOS[key]()
    assert response.status_code == int(status), response.text
    assert_conforms(method, spec_path, response)


# --- A-2: each fixture round-trips through its route unchanged -----------------------------------------------


def _record_from(name):
    body = fixture(name)
    attribution = body["attribution"]
    summary = {k: v for k, v in body.items() if k not in {"metadata", "attribution"}}
    return DiscrepancyRecord(summary, attribution)


def test_the_feed_fixture_round_trips():
    body = make_client().get("/api/discrepancies").json()
    expected = fixture("discrepancies.page.json")
    assert body["items"] == expected["items"] and body["metadata"] == expected["metadata"]
    assert isinstance(expected["next_cursor"], str)  # the fixture illustrates a mid-feed page
    assert body["next_cursor"] is None  # all six fit one page; the route does not invent a cursor


def test_an_empty_feed_round_trips():
    client = make_client(discrepancies=FixtureDiscrepancyReader([]))
    assert client.get("/api/discrepancies").json() == fixture("discrepancies.empty.json")


@pytest.mark.parametrize(
    "name",
    [
        "discrepancy.detail.json",
    ],
)
def test_each_discrepancy_report_fixture_round_trips(name):
    record = _record_from(name)
    client = make_client(discrepancies=FixtureDiscrepancyReader([record]))
    response = client.get(f"/api/discrepancies/{record.id}")
    assert response.status_code == 200
    assert response.json() == fixture(name)


def test_the_feed_health_fixture_round_trips():
    assert make_client().get("/api/feeds/health").json() == fixture("feeds.health.json")


def test_the_session_list_fixture_round_trips():
    assert make_client().get("/api/sessions").json() == fixture("sessions.list.json")


@pytest.mark.parametrize(
    ("name", "sid"), [("sessions.sealed.json", "3"), ("sessions.failed.json", "2")]
)
def test_the_session_detail_fixtures_round_trip(name, sid):
    assert make_client().get(f"/api/sessions/{sid}").json() == fixture(name)


@pytest.mark.parametrize(
    ("name", "token"),
    [
        ("me.analyst.json", "analyst"),
        ("me.privileged.json", "admin"),
        ("me.pending.json", "pending"),
    ],
)
def test_the_identity_fixtures_round_trip(name, token):
    client = make_client(auth="required", verifier=TokenVerifier())
    response = client.get("/api/me", headers=bearer(token))
    assert response.status_code == 200 and response.json() == fixture(name)


ERROR_FIXTURES = {
    "error.unauthenticated.json": ("/api/discrepancies", {}, "secured"),
    "error.forbidden.json": ("/api/discrepancies", bearer("pending"), "secured"),
    "error.not_found.json": ("/api/discrepancies/nope", {}, "open"),
    "error.validation.json": ("/api/discrepancies?limit=0", {}, "open"),
    "error.unknown_filter.json": ("/api/discrepancies?sport=football", {}, "open"),
    "error.invalid_cursor.json": ("/api/discrepancies?cursor=garbage", {}, "open"),
    "error.limit_too_large.json": ("/api/discrepancies?limit=201", {}, "open"),
    "error.not_implemented.json": ("/api/discrepancies", {}, "unconfigured"),
    "error.unavailable.json": ("/api/sessions", {}, "broken"),
}


@pytest.mark.parametrize("name", sorted(ERROR_FIXTURES))
def test_each_error_fixture_round_trips_from_a_real_condition(name):
    url, headers, kind = ERROR_FIXTURES[name]
    client = {
        "secured": lambda: make_client(auth="required", verifier=TokenVerifier()),
        "open": make_client,
        "unconfigured": lambda: make_client(auth="required"),
        "broken": lambda: make_client(sessions=BrokenReader()),
    }[kind]()
    expected = fixture(name)
    response = client.get(url, headers={**headers, "X-Request-Id": "req-0001"})
    assert (
        response.status_code
        == {
            "unauthenticated": 401,
            "forbidden": 403,
            "not_found": 404,
            "validation_failed": 422,
            "unknown_filter": 422,
            "invalid_cursor": 422,
            "limit_too_large": 422,
            "not_implemented": 501,
            "dependency_unavailable": 503,
        }[expected["error"]["code"]]
    )
    body = response.json()
    if (
        name == "error.validation.json"
    ):  # the route names the specific field; the code is the contract
        assert body["error"]["code"] == expected["error"]["code"]
        body["error"]["message"] = expected["error"]["message"]
    assert body == expected


# --- A-3b: ResponseMetadata on exactly the operations that carry it ---------------------------------------


@pytest.mark.parametrize(
    ("path", "carries"),
    [
        ("/api/discrepancies", True),
        ("/api/discrepancies/d-1006", True),
        ("/api/feeds/health", True),
        ("/api/sessions", True),
        ("/api/sessions/3", True),
        ("/api/me", False),
        ("/health", False),
    ],
)
def test_metadata_is_present_on_exactly_the_operations_that_carry_it(path, carries):
    body = make_client().get(path).json()
    assert ("metadata" in body) is carries


def test_metadata_carries_the_versions_that_do_not_exist_yet_as_null():
    metadata = make_client().get("/api/discrepancies").json()["metadata"]
    assert metadata["derivation_version"] is None
    assert metadata["identity_version"] is None
    assert metadata["detector_version"] is None
    assert metadata["run_id"] is None and metadata["manifest_ref"] is None
    assert metadata["config_version"]


# --- A-3c: codes come from real conditions and leak nothing -----------------------------------------------


def test_a_failing_reader_answers_503_with_no_host_port_or_driver_detail():
    response = make_client(discrepancies=BrokenReader()).get("/api/discrepancies")
    assert response.status_code == 503
    text = response.text
    for leak in ("db.internal", "5432", "hunter2", "password", "refused"):
        assert leak not in text
    assert response.json()["error"]["code"] == "dependency_unavailable"


def test_the_machine_code_not_the_prose_is_what_a_client_switches_on():
    codes = {
        make_client().get("/api/discrepancies?limit=0").json()["error"]["code"],
        make_client().get("/api/discrepancies?limit=201").json()["error"]["code"],
        make_client().get("/api/discrepancies?cursor=x").json()["error"]["code"],
        make_client().get("/api/discrepancies?nope=1").json()["error"]["code"],
    }
    assert codes == {"validation_failed", "limit_too_large", "invalid_cursor", "unknown_filter"}


def test_every_error_carries_the_request_id_it_was_given():
    response = make_client().get("/api/discrepancies/nope", headers={"X-Request-Id": "trace-me"})
    assert response.json()["error"]["request_id"] == "trace-me"
    assert response.headers["X-Request-Id"] == "trace-me"


def test_conflict_has_no_producing_route_in_this_unit_but_the_envelope_exists():
    """409 needs a state-changing route (freeze, re-seal); A1 has no write path (A-9), so nothing
    in this unit can honestly produce it. The mapping is tested here so the code is not untested."""
    from app.api.errors import conflict

    err = conflict("The dataset is already frozen.")
    assert (err.code, err.status) == ("conflict", 409)
    assert (
        problems("post", "/api/eval-datasets/{id}/freeze", 409, fixture("error.conflict.json"))
        == []
    )


# --- A-7: sessions match the contract against the fixture reader ----------------------------------------------


def test_sessions_validate_against_the_contract_for_every_state():
    client = make_client()
    for sid in ("4", "3", "2"):
        response = client.get(f"/api/sessions/{sid}")
        assert_conforms("get", "/api/sessions/{id}", response)
    states = {s["state"] for s in client.get("/api/sessions").json()["items"]}
    assert states == {"planned", "sealed", "failed"}


def test_a_sealed_sessions_unresolved_attempts_are_reported_distinctly_from_failures():
    counts = make_client().get("/api/sessions/3").json()["counts"]
    assert counts["failed_results"] == 36 and counts["no_result_at_seal"] == 0
    assert make_client().get("/api/sessions/2").json()["counts"]["no_result_at_seal"] is None


# --- A-8: /api/me renders all three outcomes -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("identity", "state", "privileged"),
    [
        ("analyst", "provisioned", False),
        ("privileged", "provisioned", True),
        ("pending", "pending", False),
    ],
)
def test_me_renders_each_development_identity(identity, state, privileged):
    body = make_client(identity=identity).get("/api/me").json()
    assert body["state"] == state and body["privileged"] is privileged
    if state == "pending":
        assert body["user_id"] is None and body["display_name"] is None


def test_a_pending_principal_can_see_that_it_is_pending_but_nothing_else():
    client = make_client(auth="required", verifier=TokenVerifier())
    assert client.get("/api/me", headers=bearer("pending")).json()["state"] == "pending"
    for url in ("/api/discrepancies", "/api/feeds/health", "/api/sessions", "/api/sessions/3"):
        assert client.get(url, headers=bearer("pending")).status_code == 403


# --- the sessions reader is swappable without a route change (the C-1 seam) ----------------------------------------


def test_a_different_session_reader_serves_through_the_same_route():
    sessions = [
        {
            "id": "9",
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
    ]
    client = make_client(sessions=FixtureSessionReader(sessions, {}))
    response = client.get("/api/sessions")
    assert [s["id"] for s in response.json()["items"]] == ["9"]
    assert_conforms("get", "/api/sessions", response)
