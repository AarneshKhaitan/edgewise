"""The evaluation API on PostgreSQL, as `edgewise_app`, and the dev analysts (C-8, C-22, C-23).

The readers and the commands connect with `role=edgewise_app`, so every refusal and every
acceptance below is the real grant set's, not the superuser's: the API can call its three
procedures and read, and nothing else.
"""

from __future__ import annotations

import hashlib
from urllib.parse import quote

import psycopg
import pytest

from app.api.postgres_readers import PostgresEvaluationReader
from app.evaluation import dev_analysts
from app.evaluation.commands import PostgresEvaluationCommands
from tests.api.conftest import make_client
from tests.support import evaluation as ev
from tests.support.contract import assert_conforms
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("PROC-06", "IN-04", "OUT-03", level="foundation"),
]


def as_app(url: str) -> str:
    return url + ("&" if "?" in url else "?") + "options=" + quote("-c role=edgewise_app")


def _client(url: str, identity: str = "privileged"):
    app_url = as_app(url)
    return make_client(
        identity=identity,
        evaluation=PostgresEvaluationReader(app_url),
        commands=PostgresEvaluationCommands(app_url),
    )


def _case(discrepancy: int, reference: str) -> dict:
    return {
        "discrepancy_id": str(discrepancy),
        "reference": reference,
        "rationale": f"labelled {reference}",
        "evidence_ref": f"note:{discrepancy}",
        "labelled_at": "2026-10-10T08:00:00Z",
        "case_version": "v1",
    }


@pytest.fixture
def world(fresh_db):
    ids = ev.discrepancies(fresh_db)
    with connect(fresh_db, autocommit=True) as conn:
        analysts = dev_analysts.provision(conn)
    return fresh_db, ids, analysts


# --- the dev analysts (revision 2.12, decision 3) ------------------------------------------------------


@pytest.mark.path("211", "rejection")
def test_c23_dev_analysts_are_separate_immutable_and_idempotent(fresh_db):
    with connect(fresh_db, autocommit=True) as conn:
        first = dev_analysts.provision(conn)
        assert dev_analysts.provision(conn) == first  # reused, never modified
        rows = conn.execute(
            "SELECT clerk_user_id, analyst_kind, state, is_privileged FROM analysts "
            "WHERE analyst_kind = 'human' ORDER BY clerk_user_id"
        ).fetchall()
        assert rows == [
            ("dev:admin", "human", "active", True),
            ("dev:analyst", "human", "active", False),
        ]
        ledgers = conn.execute(
            "SELECT budget_ref, cap_cents, daily_calls_cap FROM budget_ledger "
            "WHERE scope = 'account' AND account_id = ANY(%s) ORDER BY budget_ref",
            (list(first.values()),),
        ).fetchall()
        assert [(cap, calls) for _, cap, calls in ledgers] == [(0, 0), (0, 0)]  # no spend
        with pytest.raises(psycopg.errors.RestrictViolation), conn.transaction():
            conn.execute(
                "UPDATE analysts SET clerk_user_id = 'user_real' WHERE clerk_user_id = 'dev:admin'"
            )


def test_c23_the_command_refuses_outside_development(monkeypatch):
    from app.core.config import Settings

    monkeypatch.setattr(
        dev_analysts,
        "load_settings",
        lambda: Settings(
            _env_file=None,
            environment="production",
            database_url="postgresql://u:p@db/x",
            redis_url="redis://r:6379/0",
        ),
    )
    assert dev_analysts.main(["--database-url", "postgresql://unused/x"]) == 2


def test_c23_required_auth_stays_fail_closed_for_the_evaluation_routes():
    client = make_client(auth="required")
    for url in ("/api/backtests", "/api/analytics", "/api/eval-datasets"):
        response = client.get(url)
        assert response.status_code == 501 and response.json()["error"]["code"] == "not_implemented"


def test_a_principal_with_no_analyst_row_is_forbidden_to_write(fresh_db):
    ids = ev.discrepancies(fresh_db, times=(ev.T_EARLY,))
    response = _client(fresh_db).post(
        "/api/eval-datasets", json={"name": "x", "cases": [_case(ids[0], "stale_pricing")]}
    )
    assert response.status_code == 403
    with connect(fresh_db, autocommit=True) as conn:
        assert ev.count(conn, "eval_datasets") == 0


# --- the dataset lifecycle through the API (B21, C-22) ---------------------------------------------------


@pytest.mark.req("IN-04", level="foundation")
def test_b21_create_freeze_and_read_a_dataset_through_the_api(world):
    url, ids, _ = world
    client = _client(url)
    reader = client.app.state.deps.evaluation
    assert reader._rows("SELECT current_user", ()) == [("edgewise_app",)]
    cases = [_case(ids[1], "liquidity_driven"), _case(ids[0], "ambiguous")]
    created = client.post("/api/eval-datasets", json={"name": "holdout-a", "cases": cases})
    assert created.status_code == 201, created.text
    assert_conforms("post", "/api/eval-datasets", created)
    dataset = created.json()
    assert (dataset["state"], dataset["case_count"], dataset["manifest_digest"]) == (
        "draft",
        2,
        None,
    )
    did = dataset["id"]

    detail = client.get(f"/api/eval-datasets/{did}")
    assert_conforms("get", "/api/eval-datasets/{id}", detail)
    served = detail.json()["cases"]
    assert [c["discrepancy_id"] for c in served] == [str(ids[0]), str(ids[1])]  # by discrepancy
    analyst = client.app.state.deps.evaluation._analyst("dev:admin")
    assert {c["labeller_id"] for c in served} == {str(analyst)}  # the caller, never the client

    draft_packet = client.get(f"/api/eval-datasets/{did}/packet")
    assert_conforms("get", "/api/eval-datasets/{id}/packet", draft_packet)
    packet = draft_packet.json()
    assert packet["case_count"] == 2 and "reference" in packet["excluded_fields"]
    assert "liquidity_driven" not in draft_packet.text and "labelled " not in draft_packet.text

    stale = client.post(
        f"/api/eval-datasets/{did}/freeze", json={"confirm": True, "expected_case_count": 3}
    )
    assert stale.status_code == 422
    frozen = client.post(
        f"/api/eval-datasets/{did}/freeze", json={"confirm": True, "expected_case_count": 2}
    )
    assert frozen.status_code == 200, frozen.text
    assert_conforms("post", "/api/eval-datasets/{id}/freeze", frozen)
    ordered = sorted(cases, key=lambda c: int(c["discrepancy_id"]))
    text = ",".join(
        f"{c['discrepancy_id']}:{c['reference']}:{c['case_version']}:{c['evidence_ref']}"
        for c in ordered
    )
    expected = "sha256:" + hashlib.sha256(text.encode()).hexdigest()
    assert frozen.json()["state"] == "frozen" and frozen.json()["manifest_digest"] == expected
    assert client.get(f"/api/eval-datasets/{did}/packet").json()["manifest_digest"] == expected
    assert packet["manifest_digest"] == expected  # the draft's packet named the same case set
    again = client.post(
        f"/api/eval-datasets/{did}/freeze", json={"confirm": True, "expected_case_count": 2}
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "conflict"
    listed = client.get("/api/eval-datasets").json()["items"]
    assert [d["id"] for d in listed] == [did]


def test_a_case_naming_no_discrepancy_or_a_reused_name_is_refused(world):
    url, ids, _ = world
    client = _client(url)
    body = {"name": "holdout-b", "cases": [_case(ids[0], "stale_pricing")]}
    assert client.post("/api/eval-datasets", json=body).status_code == 201
    assert client.post("/api/eval-datasets", json=body).status_code == 422  # name taken
    missing = {"name": "holdout-c", "cases": [_case(987654321, "stale_pricing")]}
    response = client.post("/api/eval-datasets", json=missing)
    assert response.status_code == 422 and "987654321" not in response.text
    twice = {"name": "holdout-d", "cases": [_case(ids[0], "stale_pricing")] * 2}
    assert client.post("/api/eval-datasets", json=twice).status_code == 422
    with connect(url, autocommit=True) as conn:
        assert ev.count(conn, "eval_datasets") == 1


# --- runs through the API (C-23, C-4) -----------------------------------------------------------------


@pytest.mark.req("PROC-06", level="foundation")
def test_c4_a_run_is_created_queued_with_its_manifest_and_refused_before_anything_is_written(world):
    url, ids, _ = world
    admin = _client(url)
    draft = admin.post(
        "/api/eval-datasets", json={"name": "draft", "cases": [_case(ids[0], "stale_pricing")]}
    ).json()["id"]
    frozen = admin.post(
        "/api/eval-datasets",
        json={"name": "frozen", "cases": [_case(i, "stale_pricing") for i in ids]},
    ).json()["id"]
    admin.post(
        f"/api/eval-datasets/{frozen}/freeze", json={"confirm": True, "expected_case_count": 2}
    )

    analyst = _client(url, identity="analyst")  # runs are not privileged
    for dataset_id, message in ((draft, "not frozen"), ("424242", "does not exist")):
        refused = analyst.post("/api/backtests", json={"dataset_id": dataset_id})
        assert refused.status_code == 422 and message in refused.json()["error"]["message"]
    with connect(url, autocommit=True) as conn:
        assert ev.count(conn, "backtest_runs") == 0  # PROC-06 precedes every write

    created = analyst.post("/api/backtests", json={"dataset_id": frozen, "note": "first"})
    assert created.status_code == 202, created.text
    assert_conforms("post", "/api/backtests", created)
    run = created.json()
    assert (run["state"], run["bound_count"], run["unfinished_count"]) == ("queued", 0, 2)
    detail = analyst.get(f"/api/backtests/{run['id']}")
    assert_conforms("get", "/api/backtests/{id}", detail)
    with connect(url, autocommit=True) as conn:
        digest, threshold, detector = conn.execute(
            "SELECT m.manifest_sha256, r.threshold_ref, r.detector_method FROM backtest_runs r "
            "JOIN run_input_manifests m ON m.run_id = r.id WHERE r.id = %s",
            (int(run["id"]),),
        ).fetchone()
        pinned = conn.execute(
            "SELECT DISTINCT threshold_ref, detector_method FROM discrepancies WHERE id = ANY(%s)",
            (ids,),
        ).fetchall()
    assert detail.json()["metadata"]["manifest_ref"] == "sha256:" + bytes(digest).hex()
    assert detail.json()["metadata"]["run_id"] == int(run["id"])
    assert [(threshold, detector)] == pinned  # pinned at creation from the cases (decision 2)
    assert detail.json()["analytics"] is None
    figures = analyst.get("/api/analytics").json()["figures"]
    assert {f["state"] for f in figures.values()} == {"unavailable"}  # no completed run (C-8)
    assert figures["coverage"]["reason"] == "no completed runs"
