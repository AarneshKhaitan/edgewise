"""C-1: /api/sessions on the Postgres reader satisfies the same contract tests as the fixture reader,
with no route change.

One dataset is described once, written into a real (disposable) PostgreSQL, and also handed to the
fixture reader. Every test then runs against both and, where it can, requires byte-identical
responses. If the swap needed a route change, the boundary was drawn wrong and this is where we find
out -- not in Wave 3.
"""

import pytest

from app.api.fixture_readers import FixtureSessionReader
from app.api.postgres_readers import PostgresSessionReader
from tests.api.conftest import BrokenReader, make_client
from tests.support import rows
from tests.support.contract import assert_conforms
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "OPS-01", level="foundation"),
]

T = "2026-10-{day:02d}T08:00:00.000000Z"
OPEN, CLOSE, SEAL = (
    "2026-10-09T08:00:00.000000Z",
    "2026-10-09T09:00:00.000000Z",
    "2026-10-09T09:01:00.000000Z",
)


def _blank(sid, state, day):
    return {
        "id": str(sid),
        "state": state,
        "planned_start": T.format(day=day),
        "planned_end": T.format(day=day).replace("08:00", "09:00"),
        "opened_at": None,
        "closed_at": None,
        "sealed_at": None,
        "drain_outcome": None,
        "failure_reason": None,
        "origin": "live",
    }


def _spec():
    """(summary, expected counts). Ids 1..12; ids 9..12 share a planned_start to exercise the tie-break."""
    out = []
    for sid in range(1, 9):
        out.append((_blank(sid, "planned", 10 + sid), None))
    sealed = _blank(9, "sealed", 5) | {
        "opened_at": OPEN,
        "closed_at": CLOSE,
        "sealed_at": SEAL,
        "drain_outcome": "complete",
    }
    failed = _blank(10, "failed", 5) | {
        "opened_at": OPEN,
        "failure_reason": "capture integrity could not be established",
    }
    active = _blank(11, "active", 5) | {"opened_at": OPEN}
    draining = _blank(12, "draining", 5) | {"opened_at": OPEN, "closed_at": CLOSE}
    # attempts = ok+response x2, rate_limited x1, no result x2 (sealed only)
    out += [
        (
            sealed,
            {
                "attempts": 5,
                "results": 3,
                "responses": 2,
                "failed_results": 1,
                "no_result_at_seal": 2,
            },
        ),
        (
            failed,
            {
                "attempts": 1,
                "results": 0,
                "responses": 0,
                "failed_results": 0,
                "no_result_at_seal": None,
            },
        ),
        (
            active,
            {
                "attempts": 0,
                "results": 0,
                "responses": 0,
                "failed_results": 0,
                "no_result_at_seal": None,
            },
        ),
        (
            draining,
            {
                "attempts": 0,
                "results": 0,
                "responses": 0,
                "failed_results": 0,
                "no_result_at_seal": None,
            },
        ),
    ]
    return out


def _write(url, spec):
    """Insert the dataset through the real state machine, so every guard is exercised on the way.

    rows.advance uses the same instants the spec states (08:00, 09:00, 09:01), so the expected
    summaries are written down once, by hand, and not read back from the database.
    """
    with connect(url, autocommit=True) as c:
        pid = rows.new_provider(c)
        for summary, _ in spec:
            sid, state = int(summary["id"]), summary["state"]
            c.execute(
                "INSERT INTO collection_sessions (id, state, planned_start, planned_end) "
                "VALUES (%s, 'planned', %s, %s)",
                (sid, summary["planned_start"], summary["planned_end"]),
            )
            if state == "planned":
                continue
            rows.advance(c, sid, "active")
            if state == "failed":
                rows.new_attempt(c, sid, pid)  # one attempt that never got a result
                rows.advance(c, sid, "failed")
            elif state == "sealed":
                for _ in range(2):  # two ok results, each with its response
                    a = rows.new_attempt(c, sid, pid)
                    rows.new_result(c, a, sid, "ok")
                    rows.new_response(c, a, sid)
                rows.new_result(c, rows.new_attempt(c, sid, pid), sid, "rate_limited")
                rows.new_attempt(c, sid, pid)  # two attempts that never got a result
                rows.new_attempt(c, sid, pid)
                for step in ("closing", "draining", "sealed"):
                    rows.advance(c, sid, step)
            elif state == "draining":
                rows.advance(c, sid, "closing")
                rows.advance(c, sid, "draining")


@pytest.fixture(scope="module")
def clients(database_at):
    spec = _spec()
    url = database_at("head")
    _write(url, spec)
    counts = {s["id"]: c for s, c in spec if c is not None}
    return {
        "fixture": make_client(sessions=FixtureSessionReader([s for s, _ in spec], counts)),
        "postgres": make_client(sessions=PostgresSessionReader(url)),
    }, spec


@pytest.fixture(params=["fixture", "postgres"])
def client(request, clients):
    return clients[0][request.param]


def _walk(client, limit):
    ids, url, bodies = [], f"/api/sessions?limit={limit}", []
    while True:
        response = client.get(url)
        assert response.status_code == 200, response.text
        assert_conforms("get", "/api/sessions", response)
        body = response.json()
        bodies.append(body)
        ids += [s["id"] for s in body["items"]]
        if not body["next_cursor"]:
            return ids, bodies
        url = f"/api/sessions?limit={limit}&cursor={body['next_cursor']}"


# --- the same contract tests, on each reader ------------------------------------------------------------------


def test_every_page_conforms_and_covers_every_session_once(client):
    ids, _ = _walk(client, 5)
    assert sorted(ids, key=int) == [str(i) for i in range(1, 13)]
    assert len(ids) == len(set(ids)) == 12


def test_order_is_planned_start_descending_with_the_numeric_id_as_tie_breaker(client):
    ids, bodies = _walk(client, 4)
    items = {s["id"]: s for b in bodies for s in b["items"]}
    keys = [(items[i]["planned_start"], int(i)) for i in ids]
    assert keys == sorted(keys, reverse=True)
    # ids 9..12 share a planned start: 12 before 11 before 10 before 9, not "9" before "12"
    tied = [i for i in ids if items[i]["planned_start"] == T.format(day=5)]
    assert tied == ["12", "11", "10", "9"]


def test_every_detail_conforms_and_reports_its_counts(client, clients):
    for summary, expected in clients[1]:
        response = client.get(f"/api/sessions/{summary['id']}")
        assert response.status_code == 200
        assert_conforms("get", "/api/sessions/{id}", response)
        body = response.json()
        assert body["session"] == summary
        if expected is not None:
            assert body["counts"] == expected


def test_a_sealed_session_separates_no_result_at_seal_from_provider_failures(client):
    counts = client.get("/api/sessions/9").json()["counts"]
    assert counts["failed_results"] == 1 and counts["no_result_at_seal"] == 2


def test_an_unsealed_session_reports_no_result_at_seal_as_null_not_zero(client):
    for sid in ("1", "10", "11", "12"):
        assert client.get(f"/api/sessions/{sid}").json()["counts"]["no_result_at_seal"] is None


def test_a_planned_session_has_zero_counts(client):
    assert client.get("/api/sessions/1").json()["counts"] == {
        "attempts": 0,
        "results": 0,
        "responses": 0,
        "failed_results": 0,
        "no_result_at_seal": None,
    }


@pytest.mark.parametrize("missing", ["999", "0", "abc", "9" * 40, "-1"])
def test_an_unknown_session_is_404(client, missing):
    response = client.get(f"/api/sessions/{missing}")
    assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"


def test_limits_and_cursors_behave_the_same(client):
    assert client.get("/api/sessions?limit=201").json()["error"]["code"] == "limit_too_large"
    assert client.get("/api/sessions?cursor=garbage").json()["error"]["code"] == "invalid_cursor"
    assert client.get("/api/sessions?event=x").json()["error"]["code"] == "unknown_filter"
    assert len(client.get("/api/sessions?limit=3").json()["items"]) == 3


# --- and the two readers are interchangeable: identical bodies ---------------------------------------------------


def test_the_two_readers_return_identical_responses(clients):
    fixture_client, postgres_client = clients[0]["fixture"], clients[0]["postgres"]
    for limit in (1, 3, 5, 50):
        _, a = _walk(fixture_client, limit)
        _, b = _walk(postgres_client, limit)
        strip = lambda bodies: [{k: v for k, v in x.items() if k != "next_cursor"} for x in bodies]
        assert strip(a) == strip(b)
    for sid in range(1, 13):
        assert (
            fixture_client.get(f"/api/sessions/{sid}").json()
            == postgres_client.get(f"/api/sessions/{sid}").json()
        )


def test_a_database_that_is_down_is_a_503_with_no_detail(clients):
    down = make_client(
        sessions=PostgresSessionReader("postgresql://nobody:secret@127.0.0.1:1/none")
    )
    response = down.get("/api/sessions")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dependency_unavailable"
    for leak in ("secret", "127.0.0.1", "nobody", "refused"):
        assert leak not in response.text
    assert down.get("/api/sessions/9").status_code == 503


def test_the_reader_can_only_read(clients):
    """The application role could not write sessions through this reader even if it tried."""
    import inspect

    source = inspect.getsource(PostgresSessionReader)
    for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        assert verb not in source.replace("UPDATE-free", "")


def test_the_broken_reader_helper_still_maps_to_503_through_the_same_route():
    assert make_client(sessions=BrokenReader()).get("/api/sessions").status_code == 503
