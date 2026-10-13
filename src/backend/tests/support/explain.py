"""Row builders for the Wave 4 explanation layer (WAVE-04-ACCEPTANCE §4–§6, §17).

They go through the record's procedures wherever the record makes a procedure the only writer, so a
fixture cannot reach a state the application could not. Direct owner INSERTs are used only where the
test is about the constraint on that INSERT. Every id is taken from RETURNING, never assumed.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from decimal import Decimal

import psycopg

from tests.support.state_drivers import _new_episode

CUTOFF = "2026-10-09T12:00Z"
BEFORE = "2026-10-09T10:00Z"
AFTER = "2026-10-09T13:00Z"
SYSTEM_REF, ACCOUNT_REF = "sys", "acc-system"
REFS = {"prompt_ref": "prompt-v1", "model_ref": "groq/openai/gpt-oss-120b", "schema_ref": "attr-v1"}
_n = itertools.count(1)


def sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def ref_of(digest: bytes) -> str:
    return "sha256:" + digest.hex()


def bound(packet_tokens: int, margin: int, max_tokens: int, in_rate, out_rate) -> Decimal:
    raw = (
        Decimal(packet_tokens + margin) * Decimal(in_rate) + Decimal(max_tokens) * Decimal(out_rate)
    ) / Decimal(10**6)
    return raw.quantize(Decimal("0.0001"))


# --- identity and money -------------------------------------------------------------------------------


def system_analyst(conn: psycopg.Connection) -> int:
    return conn.execute("SELECT id FROM analysts WHERE analyst_kind = 'system'").fetchone()[0]


def human(conn: psycopg.Connection, *, state: str = "active", privileged: bool = False) -> int:
    activated = "now()" if state == "active" else "NULL"
    return conn.execute(
        "INSERT INTO analysts (analyst_kind, clerk_user_id, state, is_privileged, created_at, "
        f"activated_at) VALUES ('human', %s, %s, %s, now(), {activated}) RETURNING id",
        (f"user_test{next(_n)}", state, privileged),
    ).fetchone()[0]


def ledgers(
    conn: psycopg.Connection, *, system_cap="1000", account_cap="1000", daily=25
) -> tuple[str, str]:
    """The one system ledger and the system analyst's account ledger (operator configuration)."""
    conn.execute(
        "INSERT INTO budget_ledger (budget_ref, scope, cap_cents, daily_calls_cap, updated_at) "
        "VALUES (%s, 'system', %s, %s, now())",
        (SYSTEM_REF, system_cap, daily),
    )
    conn.execute(
        "INSERT INTO budget_ledger (budget_ref, scope, account_id, cap_cents, daily_calls_cap, "
        "updated_at) VALUES (%s, 'account', %s, %s, %s, now())",
        (ACCOUNT_REF, system_analyst(conn), account_cap, daily),
    )
    return SYSTEM_REF, ACCOUNT_REF


def price(
    conn,
    *,
    ref="groq-test-p1",
    in_rate="15",
    out_rate="75",
    provider="groq",
    model="openai/gpt-oss-120b",
) -> str:
    conn.execute(
        "INSERT INTO llm_prices (price_ref, provider, model_id, input_cents_per_mtok, "
        "output_cents_per_mtok, recorded_at, source) VALUES (%s,%s,%s,%s,%s,now(),'test fixture')",
        (ref, provider, model, in_rate, out_rate),
    )
    return ref


def ledger(conn, ref: str) -> tuple[Decimal, Decimal, Decimal, str]:
    return conn.execute(
        "SELECT reserved_cents, spent_cents, cap_cents, fault_state FROM budget_ledger "
        "WHERE budget_ref = %s",
        (ref,),
    ).fetchone()


# --- episodes, evidence and packets -------------------------------------------------------------------


def episode_revision(conn: psycopg.Connection) -> tuple[int, int]:
    episode = _new_episode(conn, "open")
    conn.execute(
        "INSERT INTO episode_revisions (episode_id, revision, created_at, created_seq, reason, "
        "policy_ref, statistic) VALUES (%s, 1, now(), 1, 'episode_opened', "
        "'b17-deferred-single-revision', 0.2)",
        (episode,),
    )
    return episode, 1


def evidence_item(
    conn, *, observed: str = BEFORE, published: str | None = None, body: bytes | None = None
) -> tuple[int, object]:
    body = body if body is not None else f"evidence body {next(_n)}".encode()
    digest = sha(body)
    return conn.execute(
        "INSERT INTO evidence_items (source_id, source_ref, published_at, first_observed_at, title, "
        "body_sha256, payload_ref) VALUES ('fixture', %s, %s, %s, 't', %s, %s) "
        "RETURNING id, available_at",
        (f"ref-{next(_n)}", published, observed, digest, ref_of(digest)),
    ).fetchone()


def snapshot(conn, item_ids, *, cutoff: str = CUTOFF) -> int:
    """A snapshot and its items in one transaction, so the deferred count check sees both."""
    with conn.transaction():
        sid = conn.execute(
            "INSERT INTO evidence_snapshots (cutoff_at, built_at, item_count, query_ref) "
            "VALUES (%s, now(), %s, 'fixture-query') RETURNING id",
            (cutoff, len(item_ids)),
        ).fetchone()[0]
        for item in item_ids:
            conn.execute(
                "INSERT INTO evidence_snapshot_items (snapshot_id, evidence_item_id, cutoff_at, "
                "available_at) SELECT %s, id, %s, available_at FROM evidence_items WHERE id = %s",
                (sid, cutoff, item),
            )
    return sid


def packet(
    conn,
    *,
    tokens: int = 2000,
    body: bytes | None = None,
    refs: dict | None = None,
    tokenizer: str = "utf8-bytes-v1",
) -> bytes:
    body = body if body is not None else f"canonical packet {next(_n)}".encode()
    digest = sha(body)
    r = {**REFS, **(refs or {})}
    conn.execute(
        "INSERT INTO explanation_request_packets (packet_sha256, canonical_bytes, tokenizer_ref, "
        "token_count, prompt_ref, schema_ref, model_ref, counted_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,now())",
        (digest, len(body), tokenizer, tokens, r["prompt_ref"], r["schema_ref"], r["model_ref"]),
    )
    return digest


def artifact(
    conn, body: bytes = b'{"classification":"unresolved"}', status: int | None = 200
) -> bytes:
    digest = sha(body)
    conn.execute(
        "INSERT INTO llm_response_artifacts (response_sha256, byte_length, http_status, received_at) "
        "VALUES (%s, %s, %s, now()) ON CONFLICT DO NOTHING",
        (digest, len(body), status),
    )
    return digest


# --- jobs, through the procedures ------------------------------------------------------------------


def live_job(conn, *, cutoff: str = CUTOFF, refs: dict | None = None, episode=None) -> int:
    episode_id, revision = episode or episode_revision(conn)
    r = {**REFS, **(refs or {})}
    return conn.execute(
        "SELECT create_live_explanation_job(%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            episode_id,
            revision,
            cutoff,
            SYSTEM_REF,
            ACCOUNT_REF,
            r["prompt_ref"],
            r["model_ref"],
            r["schema_ref"],
        ),
    ).fetchone()[0]


def bound_job(conn, *, items: int = 2, tokens: int = 2000) -> dict:
    job = live_job(conn)
    item_ids = [evidence_item(conn)[0] for _ in range(items)]
    snap = snapshot(conn, item_ids)
    pkt = packet(conn, tokens=tokens)
    conn.execute("SELECT bind_job_evidence(%s, %s, %s)", (job, snap, pkt))
    return {"job": job, "snapshot": snap, "packet": pkt, "items": item_ids}


def transition(conn, job: int, to: str, reason: str | None = None) -> None:
    conn.execute("SELECT transition_explanation_job(%s, NULL, %s, %s)", (job, to, reason))


def begin(
    conn,
    job: int,
    price_ref: str,
    *,
    max_tokens: int = 4096,
    margin: int = 256,
    ttl: str = "5 minutes",
) -> int:
    return conn.execute(
        "SELECT begin_attempt(%s, NULL, 'attribution', 'groq-default', %s, %s, %s, %s, %s::interval)",
        (job, sha(f"request {job}".encode()), price_ref, max_tokens, margin, ttl),
    ).fetchone()[0]


def settle(
    conn,
    job: int,
    attempt: int,
    outcome: str,
    response: bytes | None,
    tin=None,
    tout=None,
    reasoning=None,
    latency: int | None = 1200,
) -> str:
    return conn.execute(
        "SELECT settle_attempt(%s, %s, NULL, %s, %s, %s, 'stop', %s, %s, %s)",
        (job, attempt, outcome, response, latency, tin, tout, reasoning),
    ).fetchone()[0]


def commit(
    conn,
    job: int,
    attempt: int,
    classification: str = "information_driven",
    confidence: str | None = "0.8",
    narrative: str = "a narrative",
    citations: list[int] | None = None,
) -> None:
    cites = [{"evidence_item_id": i, "quoted_span": None} for i in (citations or [])]
    conn.execute(
        "SELECT commit_explanation(%s, NULL, %s, %s, %s, %s, %s::jsonb)",
        (job, attempt, classification, confidence, narrative, json.dumps(cites)),
    )


def ok_attempt(conn, job: int, price_ref: str, *, tin: int = 1800, tout: int = 900) -> int:
    """A running job's attempt, begun and settled ok with a retained response."""
    attempt = begin(conn, job, price_ref)
    settle(conn, job, attempt, "ok", artifact(conn), tin, tout)
    return attempt


PRICE_REF = "groq-test-p1"


def money_world(conn, **ledger_kw) -> str:
    """Ledgers and a price: everything a job needs before it can attempt."""
    ledgers(conn, **ledger_kw)
    return price(conn, ref=PRICE_REF)


def ensure_money(conn) -> str:
    """money_world, idempotently, for databases shared across tests (the meta-test driver)."""
    if not conn.execute(
        "SELECT 1 FROM budget_ledger WHERE budget_ref = %s", (SYSTEM_REF,)
    ).fetchone():
        return money_world(conn, system_cap="100000", account_cap="100000", daily=100000)
    return PRICE_REF


# --- direct owner writes, for tests about the constraint on that write --------------------------------


def refuses(conn, error, name: str, sql: str, params=()) -> None:
    """Assert `sql` is refused with `error` and that the message names `name` (which one fired)."""
    import pytest

    with pytest.raises(error, match=name), conn.transaction():
        conn.execute(sql, params)


def direct_job(conn, **over) -> int:
    """An explanation_jobs row written by the owner, for CHECK/FK/trigger tests on the row itself."""
    episode_id, revision = over.pop("episode", None) or episode_revision(conn)
    row = {
        "episode_id": episode_id,
        "episode_revision": revision,
        "requested_by": system_analyst(conn),
        "run_id": None,
        "run_cutoff_at": None,
        "epoch": None,
        "state": "queued",
        "retry_count": 0,
        "cutoff_at": CUTOFF,
        "system_budget_ref": SYSTEM_REF,
        "account_budget_ref": ACCOUNT_REF,
        **REFS,
        **over,
    }
    cols = ", ".join(row)
    vals = ", ".join(f"%({c})s" for c in row)
    return conn.execute(
        f"INSERT INTO explanation_jobs ({cols}, created_at) VALUES ({vals}, now()) RETURNING id",
        row,
    ).fetchone()[0]


def run_fixture(conn, *, cutoff: str = CUTOFF, requested_by: int | None = None) -> dict:
    """A running backtest run with a current lease, written by the owner for constraint tests.

    The dataset is frozen with no cases (owner INSERT, so the lifecycle trigger does not apply);
    the run is inserted directly in `running`; the lease comes from acquire_run_lease, so the
    capability is real. Tests about run creation itself go through create_backtest_run instead.
    """
    actor = requested_by or human(conn)
    dataset = conn.execute(
        "INSERT INTO eval_datasets (slug, state, created_by, created_at, frozen_at, manifest_sha256, "
        "case_method) VALUES (%s, 'frozen', %s, now(), now(), %s, 'fixture') RETURNING id",
        (f"fixture-{next(_n)}", actor, sha(b"empty")),
    ).fetchone()[0]
    run = conn.execute(
        "INSERT INTO backtest_runs (requested_by, dataset_id, state, requested_at, cutoff_at, "
        "detector_method, threshold_ref, metric_method) "
        "VALUES (%s, %s, 'running', now(), %s, 'd', 't', 'm') RETURNING id",
        (actor, dataset, cutoff),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO run_input_manifests (run_id, is_final, frozen_at, manifest_sha256) "
        "VALUES (%s, true, now(), %s)",
        (run, sha(b"no members")),
    )
    capability = conn.execute(
        "SELECT acquire_run_lease(%s, 'fixture', '1 hour'::interval)", (run,)
    ).fetchone()[0]
    return {
        "run": run,
        "cutoff": cutoff,
        "capability": capability,
        "epoch": 1,
        "dataset": dataset,
        "requested_by": actor,
    }


def replay_job(conn, *, run: dict | None = None, **over) -> int:
    run = run or run_fixture(conn)
    over.setdefault("cutoff_at", run["cutoff"])
    return direct_job(
        conn, run_id=run["run"], run_cutoff_at=run["cutoff"], epoch=run["epoch"], **over
    )


def running_job(conn, *, items: int = 2, tokens: int = 2000) -> dict:
    built = bound_job(conn, items=items, tokens=tokens)
    transition(conn, built["job"], "running")
    return built


def count(conn, table: str, where: str = "true", params=()) -> int:
    return conn.execute(f"SELECT count(*) FROM {table} WHERE {where}", params).fetchone()[0]
