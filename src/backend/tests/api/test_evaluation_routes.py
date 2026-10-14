"""The nine Wave 4 evaluation operations against the contract (record §8.1; C-8, C-22, C-23).

Fixture-backed and storage-free: the Postgres reader and the procedures are exercised in
tests/integration/wave4/test_evaluation_api.py. Here every documented status of every operation
is produced from a real condition and validated against docs/api/openapi.yaml, each fixture
round-trips, and a write reaches its command only after authentication, privilege, the body and
the analyst resolution have all passed.
"""

from __future__ import annotations

import pytest

from app.api.fixture_readers import FixtureEvaluationReader
from app.evaluation.commands import Refused, StoreUnavailable
from tests.api.conftest import BrokenReader, TokenVerifier, bearer, fixture, make_client
from tests.support.contract import assert_conforms, documented_statuses

pytestmark = pytest.mark.req("PROC-06", "OUT-03", "IN-04", level="foundation")

CASE = fixture("evaldataset.create.json")["cases"][0]
CREATE = fixture("evaldataset.create.json")
FREEZE = {"confirm": True, "expected_case_count": 3}


class FakeCommands:
    """Records each call; answers with a fixture id, or raises what it was told to."""

    def __init__(self, fail: Exception | None = None):
        self.fail = fail
        self.calls: list[tuple] = []

    async def create_dataset(self, analyst, name, cases):
        self.calls.append(("create_dataset", analyst, name, cases))
        if self.fail:
            raise self.fail
        return "ds-1"

    async def freeze_dataset(self, dataset_id, expected):
        self.calls.append(("freeze_dataset", dataset_id, expected))
        if self.fail:
            raise self.fail

    async def create_backtest(self, analyst, dataset_id, note):
        self.calls.append(("create_backtest", analyst, dataset_id, note))
        if self.fail:
            raise self.fail
        return "14"


class NoAnalyst(FixtureEvaluationReader):
    async def analyst(self, user_id):
        return None


class BrokenEvaluation(BrokenReader):
    async def analyst(self, _):
        return 1

    async def backtests(self, **_):
        await self.page()

    async def backtest(self, _):
        await self.get(None)

    async def analytics(self):
        await self.get(None)

    datasets = backtests
    dataset = backtest
    packet = backtest


def _secured(**kw):
    return make_client(auth="required", verifier=TokenVerifier(), **kw)


ADMIN = bearer("admin")


def _scenarios():
    open_ = make_client(identity="privileged", commands=FakeCommands())
    fixture_mode = make_client(identity="privileged")  # fixture commands: no writes
    broken = make_client(identity="privileged", evaluation=BrokenEvaluation())
    s = {}

    def add(method, path, status, call):
        s[(method, path, status)] = call

    add("get", "/api/backtests", "200", lambda: open_.get("/api/backtests"))
    add("get", "/api/backtests", "422", lambda: open_.get("/api/backtests?limit=0"))
    add(
        "post",
        "/api/backtests",
        "202",
        lambda: open_.post("/api/backtests", json={"dataset_id": "ds-2"}),
    )
    add(
        "post", "/api/backtests", "422", lambda: open_.post("/api/backtests", json={"dataset": "x"})
    )
    add("get", "/api/backtests/{id}", "200", lambda: open_.get("/api/backtests/12"))
    add("get", "/api/backtests/{id}", "404", lambda: open_.get("/api/backtests/999"))
    add("get", "/api/analytics", "200", lambda: open_.get("/api/analytics"))
    add("get", "/api/eval-datasets", "200", lambda: open_.get("/api/eval-datasets"))
    add("get", "/api/eval-datasets", "422", lambda: open_.get("/api/eval-datasets?cursor=x"))
    add("post", "/api/eval-datasets", "201", lambda: open_.post("/api/eval-datasets", json=CREATE))
    add(
        "post",
        "/api/eval-datasets",
        "422",
        lambda: open_.post("/api/eval-datasets", json={**CREATE, "cases": []}),
    )
    add("get", "/api/eval-datasets/{id}", "200", lambda: open_.get("/api/eval-datasets/ds-1"))
    add("get", "/api/eval-datasets/{id}", "404", lambda: open_.get("/api/eval-datasets/nope"))
    add(
        "post",
        "/api/eval-datasets/{id}/freeze",
        "200",
        lambda: open_.post("/api/eval-datasets/ds-1/freeze", json=FREEZE),
    )
    add(
        "post",
        "/api/eval-datasets/{id}/freeze",
        "404",
        lambda: make_client(
            identity="privileged", commands=FakeCommands(Refused("not_found", "No such resource."))
        ).post("/api/eval-datasets/nope/freeze", json=FREEZE),
    )
    add(
        "post",
        "/api/eval-datasets/{id}/freeze",
        "409",
        lambda: make_client(
            identity="privileged",
            commands=FakeCommands(Refused("conflict", "The dataset is already frozen.")),
        ).post("/api/eval-datasets/ds-2/freeze", json=FREEZE),
    )
    add(
        "post",
        "/api/eval-datasets/{id}/freeze",
        "422",
        lambda: open_.post("/api/eval-datasets/ds-1/freeze", json={**FREEZE, "confirm": False}),
    )
    add(
        "get",
        "/api/eval-datasets/{id}/packet",
        "200",
        lambda: open_.get("/api/eval-datasets/ds-2/packet"),
    )
    add(
        "get",
        "/api/eval-datasets/{id}/packet",
        "404",
        lambda: open_.get("/api/eval-datasets/ds-1/packet"),
    )

    urls = {
        "/api/backtests": "/api/backtests",
        "/api/backtests/{id}": "/api/backtests/12",
        "/api/analytics": "/api/analytics",
        "/api/eval-datasets": "/api/eval-datasets",
        "/api/eval-datasets/{id}": "/api/eval-datasets/ds-1",
        "/api/eval-datasets/{id}/freeze": "/api/eval-datasets/ds-1/freeze",
        "/api/eval-datasets/{id}/packet": "/api/eval-datasets/ds-2/packet",
    }
    bodies = {
        "/api/backtests": {"dataset_id": "ds-2"},
        "/api/eval-datasets": CREATE,
        "/api/eval-datasets/{id}/freeze": FREEZE,
    }
    sec, unconfigured = _secured(), make_client(auth="required")
    for method, path in OPERATIONS:
        url, body = urls[path], bodies.get(path)

        def call(client, headers=None, m=method, u=url, b=body):
            kwargs = {"headers": headers or {}}
            if m == "post":
                kwargs["json"] = b
            return getattr(client, m)(u, **kwargs)

        add(method, path, "401", lambda c=call: c(sec))
        add(method, path, "403", lambda c=call: c(sec, bearer("pending")))
        add(method, path, "501", lambda c=call: c(unconfigured))
        if method == "get":
            add(method, path, "503", lambda c=call: c(broken))
        else:
            add(method, path, "503", lambda c=call: c(fixture_mode))
    return s


OPERATIONS = [
    ("get", "/api/backtests"),
    ("post", "/api/backtests"),
    ("get", "/api/backtests/{id}"),
    ("get", "/api/analytics"),
    ("get", "/api/eval-datasets"),
    ("post", "/api/eval-datasets"),
    ("get", "/api/eval-datasets/{id}"),
    ("post", "/api/eval-datasets/{id}/freeze"),
    ("get", "/api/eval-datasets/{id}/packet"),
]
SCENARIOS = _scenarios()


@pytest.mark.parametrize(("method", "path"), OPERATIONS, ids=[f"{m}-{p}" for m, p in OPERATIONS])
def test_every_documented_status_is_produced_by_a_scenario(method, path):
    covered = {status for (m, p, status) in SCENARIOS if (m, p) == (method, path)}
    assert covered == documented_statuses(method, path)


@pytest.mark.parametrize("key", sorted(SCENARIOS), ids=lambda k: f"{k[0]}-{k[1]}-{k[2]}")
def test_each_scenario_yields_its_status_and_conforms(key):
    method, path, status = key
    response = SCENARIOS[key]()
    assert response.status_code == int(status), response.text
    assert_conforms(method, path, response)


# --- fixtures round-trip (A-2) ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("/api/backtests/12", "backtest.completed.json"),
        ("/api/backtests/13", "backtest.running.json"),
        ("/api/backtests/14", "backtest.queued.json"),
        ("/api/backtests/15", "backtest.partial.json"),
        ("/api/backtests/16", "backtest.failed.json"),
        ("/api/backtests/17", "backtest.aborted.json"),
        ("/api/eval-datasets/ds-1", "evaldataset.draft.json"),
        ("/api/eval-datasets/ds-2", "evaldataset.frozen.json"),
        ("/api/eval-datasets/ds-2/packet", "evaldataset.packet.json"),
    ],
)
def test_each_detail_fixture_round_trips(url, name):
    body = make_client(identity="privileged").get(url).json()
    expected = fixture(name)
    assert {k: v for k, v in body.items() if k != "metadata"} == {
        k: v for k, v in expected.items() if k != "metadata"
    }
    assert body["metadata"]["run_id"] == expected["metadata"]["run_id"]
    assert body["metadata"]["manifest_ref"] == expected["metadata"]["manifest_ref"]


def test_lists_are_newest_first_with_the_id_breaking_ties():
    client = make_client(identity="privileged")
    runs = [r["id"] for r in client.get("/api/backtests").json()["items"]]
    assert runs == sorted(runs, key=int, reverse=True)
    one = client.get("/api/backtests?limit=1").json()
    assert one["next_cursor"] and len(one["items"]) == 1
    rest = client.get(f"/api/backtests?cursor={one['next_cursor']}").json()["items"]
    assert [one["items"][0]["id"], *[r["id"] for r in rest]] == runs


def test_analytics_never_serves_clv_as_a_number():
    figures = make_client().get("/api/analytics").json()["figures"]
    assert figures["clv"]["state"] == "unavailable" and figures["clv"]["value"] is None
    assert figures["clv"]["reason"]


# --- the write path: order of checks and the refusal mapping -----------------------------------------------


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        ("post", "/api/eval-datasets", CREATE),
        ("post", "/api/eval-datasets/ds-1/freeze", FREEZE),
        ("get", "/api/eval-datasets/ds-2", None),
        ("get", "/api/eval-datasets/ds-2/packet", None),
    ],
)
def test_datasets_are_privileged_and_a_refusal_reveals_nothing(method, url, body):
    commands = FakeCommands()
    client = _secured(commands=commands)
    kwargs = {"json": body} if body is not None else {}
    plain = getattr(client, method)(url, headers=bearer("analyst"), **kwargs)
    assert plain.status_code == 403 and plain.json()["error"]["code"] == "forbidden"
    assert commands.calls == []
    admin = getattr(client, method)(url, headers=ADMIN, **kwargs)
    assert admin.status_code in (200, 201)


def test_a_principal_without_an_analyst_row_is_refused_before_any_write():
    commands = FakeCommands()
    client = make_client(identity="privileged", commands=commands, evaluation=NoAnalyst())
    for url, body in (
        ("/api/backtests", {"dataset_id": "ds-2"}),
        ("/api/eval-datasets", CREATE),
        ("/api/eval-datasets/ds-1/freeze", FREEZE),
    ):
        response = client.post(url, json=body)
        assert response.status_code == 403, url
    assert commands.calls == []


def test_an_unauthenticated_body_is_never_parsed():
    response = _secured().post("/api/eval-datasets", content=b"{not json")
    assert response.status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {**CREATE, "cases": [{k: v for k, v in CASE.items() if k != "rationale"}]},
        {**CREATE, "cases": [{**CASE, "labeller_id": "7"}]},  # never client-asserted
        {**CREATE, "cases": [{**CASE, "reference": "unknown"}]},
        {**CREATE, "cases": [{**CASE, "labelled_at": "yesterday"}]},
        {**CREATE, "cases": [{**CASE, "rationale": "  "}]},
        {**CREATE, "name": ""},
    ],
)
def test_b21_a_case_lacking_an_in04_field_is_refused_before_the_store(body):
    commands = FakeCommands()
    response = make_client(identity="privileged", commands=commands).post(
        "/api/eval-datasets", json=body
    )
    assert response.status_code == 422 and commands.calls == []


def test_the_command_receives_the_caller_as_labeller_and_the_cases_unchanged():
    commands = FakeCommands()
    client = make_client(identity="privileged", commands=commands)
    assert client.post("/api/eval-datasets", json=CREATE).status_code == 201
    (_, analyst, name, cases) = commands.calls[0]
    assert analyst == FixtureEvaluationReader.SYNTHETIC_ANALYST and name == CREATE["name"]
    assert [c["discrepancy_id"] for c in cases] == [c["discrepancy_id"] for c in CREATE["cases"]]
    assert all(set(c) == set(CASE) for c in cases)


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (Refused("validation", "The dataset is not frozen."), 422, "validation_failed"),
        (Refused("not_found", "No such resource."), 404, "not_found"),
        (Refused("conflict", "The dataset is already frozen."), 409, "conflict"),
        (StoreUnavailable("db.internal:5432 refused"), 503, "dependency_unavailable"),
    ],
)
def test_a_refusal_maps_to_its_code_with_fixed_text(error, status, code):
    client = make_client(identity="privileged", commands=FakeCommands(error))
    response = client.post("/api/eval-datasets/ds-1/freeze", json=FREEZE)
    assert response.status_code == status and response.json()["error"]["code"] == code
    assert "5432" not in response.text


def test_freeze_needs_explicit_confirmation_and_the_count_shown():
    commands = FakeCommands()
    client = make_client(identity="privileged", commands=commands)
    for body in ({"confirm": False, "expected_case_count": 3}, {"expected_case_count": 3}, {}):
        assert client.post("/api/eval-datasets/ds-1/freeze", json=body).status_code == 422
    assert commands.calls == []
    assert client.post("/api/eval-datasets/ds-1/freeze", json=FREEZE).status_code == 200
    assert commands.calls == [("freeze_dataset", "ds-1", 3)]


def test_any_provisioned_analyst_may_list_datasets_but_never_see_a_label():
    """Revision 2.14, row 4: the list is open so a backtest can be started by choosing a frozen
    dataset; a pending principal is still refused, and the list carries no reference label."""
    client = _secured()
    listed = client.get("/api/eval-datasets", headers=bearer("analyst"))
    assert listed.status_code == 200
    assert_conforms("get", "/api/eval-datasets", listed)
    for item in listed.json()["items"]:
        assert set(item) == {
            "id",
            "name",
            "state",
            "case_count",
            "created_at",
            "frozen_at",
            "manifest_digest",
            "origin",
        }
    assert client.get("/api/eval-datasets", headers=bearer("pending")).status_code == 403
