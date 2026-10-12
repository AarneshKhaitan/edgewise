"""The money: attempts, the exact bound, results, reservations, settlements and the two ledgers.

WAVE-04-ACCEPTANCE §4.3, §4.4; paths 92, 103–108, 111, 124–130, 138–143, 150–155, 174, 183–189;
criteria A-8, A-8b, A-8c, A-22, A-25, A-26, A-27, A-31, A-32, A-34, A-37, A-41. The arithmetic uses
the record's placeholder rates (15 and 75 cents per MTok), never a quoted price.
"""

from __future__ import annotations

from decimal import Decimal

import psycopg
import pytest

from tests.support import explain as x
from tests.support.race import Worker, wait_until_blocked

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("RES-01", "VAL-05", level="foundation"),
]

CHECK, FK, UNIQUE = (
    psycopg.errors.CheckViolation,
    psycopg.errors.ForeignKeyViolation,
    psycopg.errors.UniqueViolation,
)
STATE = psycopg.errors.ObjectNotInPrerequisiteState
APPEND = psycopg.errors.RestrictViolation
BOUND = Decimal("0.3410")  # 2000-token packet, 256 margin, 4096 max tokens, 15/75 per MTok
BEGIN_SQL = "SELECT begin_attempt(%s, NULL, 'attribution', 'd', %s, %s, 4096, 256, '5 minutes')"


def _conn(url, **ledger_kw):
    c = psycopg.connect(url, autocommit=True)
    x.money_world(c, **ledger_kw)
    return c


@pytest.fixture
def conn(fresh_db):
    with _conn(fresh_db) as c:
        yield c


def _attempt_row(conn, job: int, **over) -> None:
    """An attempt written by the owner, for tests about the constraints on that row."""
    pkt = conn.execute(
        "SELECT packet_sha256 FROM explanation_job_evidence WHERE job_id = %s", (job,)
    ).fetchone()[0]
    row = {
        "job_id": job,
        "attempt_no": 1,
        "stage": "s",
        "provider": "groq",
        "model_id": "openai/gpt-oss-120b",
        "schema_ref": "attr-v1",
        "prompt_ref": "prompt-v1",
        "request_sha256": x.sha(b"req"),
        "price_ref": x.PRICE_REF,
        "input_cents_per_mtok": "15",
        "output_cents_per_mtok": "75",
        "packet_sha256": pkt,
        "tokenizer_ref": "utf8-bytes-v1",
        "input_tokens_counted": 2000,
        "input_margin_tokens": 256,
        "max_tokens": 4096,
        "reserved_cents": BOUND,
        **over,
    }
    cols = ", ".join(row)
    conn.execute(
        f"INSERT INTO explanation_attempts ({cols}, started_at) "
        f"VALUES ({', '.join(f'%({c})s' for c in row)}, now())",
        row,
    )


def _result_row(conn, job: int, attempt: int, **over) -> None:
    row = {
        "job_id": job,
        "attempt_no": attempt,
        "outcome": "ok",
        "response_sha256": x.artifact(conn),
        "input_tokens": 1800,
        "output_tokens": 900,
        "price_ref": x.PRICE_REF,
        "input_cents_per_mtok": "15",
        "output_cents_per_mtok": "75",
        "max_tokens": 4096,
        "reserved_cents": BOUND,
        "provider_reported_cents": Decimal("0.0945"),
        **over,
    }
    cols = ", ".join(row)
    conn.execute(
        f"INSERT INTO explanation_attempt_results ({cols}, finished_at) "
        f"VALUES ({', '.join(f'%({c})s' for c in row)}, now())",
        row,
    )


# --- the attempt and its bound ---------------------------------------------------------------------


@pytest.mark.path("138", "rejection")
def test_the_reservation_is_exactly_the_bound(conn):
    job = x.running_job(conn)["job"]
    for wrong in ("0.0500", "9.9999"):
        with pytest.raises(CHECK, match="explanation_attempts_reservation_is_the_bound"):
            with conn.transaction():
                _attempt_row(conn, job, reserved_cents=wrong)
    _attempt_row(conn, job)
    assert conn.execute(
        "SELECT reserved_cents FROM explanation_attempts WHERE job_id = %s", (job,)
    ).fetchone() == (BOUND,)


@pytest.mark.path("139", "rejection")
@pytest.mark.path("140", "rejection")
def test_the_price_row_must_match_provider_model_and_rates(conn):
    x.price(conn, ref="other-pX", provider="other")
    job = x.running_job(conn)["job"]
    for over in (
        {"price_ref": "other-pX"},
        {
            "input_cents_per_mtok": "1",
            "output_cents_per_mtok": "1",
            "reserved_cents": Decimal("0.0064"),
        },
    ):
        with pytest.raises(FK, match="explanation_attempts_price_ref_provider_model_id"):
            with conn.transaction():
                _attempt_row(conn, job, **over)
    _attempt_row(conn, job)
    assert x.count(conn, "explanation_attempts", "job_id = %s", (job,)) == 1


@pytest.mark.path("141", "rejection")
@pytest.mark.path("184", "rejection")
def test_the_input_count_is_the_packets_recorded_count(conn):
    job = x.running_job(conn)["job"]
    with pytest.raises(FK, match="explanation_attempts_packet_sha256_tokenizer_ref"):
        with conn.transaction():
            _attempt_row(conn, job, input_tokens_counted=10, reserved_cents=Decimal("0.3112"))
    with pytest.raises(FK, match="explanation_attempts_packet_sha256_tokenizer_ref"):
        with conn.transaction():
            _attempt_row(conn, job, packet_sha256=x.sha(b"never registered"))
    _attempt_row(conn, job)
    assert x.count(conn, "explanation_attempts", "job_id = %s", (job,)) == 1


@pytest.mark.path("160", "rejection")
def test_the_sent_packet_is_the_bound_packet(conn):
    job = x.running_job(conn)["job"]
    other = x.packet(conn)  # a valid, counted packet that is not this job's
    with pytest.raises(FK, match="explanation_attempts_job_id_packet_sha256_fkey"):
        with conn.transaction():
            _attempt_row(conn, job, packet_sha256=other)
    _attempt_row(conn, job)
    assert x.count(conn, "explanation_attempts", "job_id = %s", (job,)) == 1


@pytest.mark.path("78", "rejection")
@pytest.mark.req("VAL-03", level="foundation")
def test_a22_an_attempt_exists_at_initiation_and_is_append_only(conn):
    job = x.running_job(conn)["job"]
    attempt = x.begin(conn, job, x.PRICE_REF)
    assert x.count(conn, "explanation_attempts", "job_id = %s", (job,)) == 1
    assert x.count(conn, "explanation_attempt_results", "job_id = %s", (job,)) == 0  # in flight
    x.refuses(
        conn,
        APPEND,
        "append-only",
        "UPDATE explanation_attempts SET stage = 'x' WHERE job_id = %s",
        (job,),
    )
    x.refuses(
        conn, APPEND, "append-only", "DELETE FROM explanation_attempts WHERE job_id = %s", (job,)
    )
    assert attempt == 1


# --- results ----------------------------------------------------------------------------------------


@pytest.mark.path("103", "rejection")
@pytest.mark.path("104", "rejection")
def test_a_result_needs_its_attempt_and_there_is_only_one(conn):
    job = x.running_job(conn)["job"]
    with pytest.raises(FK, match="explanation_attempt_results_job_id_attempt_no_fkey"):
        with conn.transaction():
            _result_row(conn, job, 7)
    attempt = x.ok_attempt(conn, job, x.PRICE_REF)
    x.refuses(
        conn,
        UNIQUE,
        "explanation_attempt_results_pkey",
        "SELECT settle_attempt(%s, %s, NULL, 'ok', %s, 1, 'stop', 1800, 900, NULL)",
        (job, attempt, x.artifact(conn)),
    )
    assert x.count(conn, "explanation_attempt_results", "job_id = %s", (job,)) == 1


@pytest.mark.path("125", "rejection")
@pytest.mark.path("126", "rejection")
@pytest.mark.path("127", "rejection")
def test_a_results_cost_is_derived_from_its_attempts_price(conn):
    x.price(conn, ref="groq-test-p2")
    job = x.running_job(conn)["job"]
    _attempt_row(conn, job)
    with pytest.raises(CHECK, match="attempt_results_cost_derived"), conn.transaction():
        _result_row(conn, job, 1, provider_reported_cents=Decimal("9.9999"))
    with pytest.raises(FK, match="explanation_attempt_results_job_id_attempt_no_input_cents"):
        with conn.transaction():
            _result_row(
                conn,
                job,
                1,
                input_cents_per_mtok="1",
                output_cents_per_mtok="1",
                provider_reported_cents=Decimal("0.0027"),
            )
    with pytest.raises(FK, match="explanation_attempt_results_job_id_attempt_no_price_ref_fkey"):
        with conn.transaction():
            _result_row(conn, job, 1, price_ref="groq-test-p2")
    _result_row(conn, job, 1)
    assert conn.execute(
        "SELECT provider_reported_cents FROM explanation_attempt_results WHERE job_id = %s", (job,)
    ).fetchone() == (Decimal("0.0945"),)


@pytest.mark.path("142", "rejection")
def test_reasoning_tokens_are_a_subset_of_output_tokens(conn):
    job = x.running_job(conn)["job"]
    attempt = x.begin(conn, job, x.PRICE_REF)
    x.refuses(
        conn,
        CHECK,
        "attempt_results_reasoning_subset",
        "SELECT settle_attempt(%s, %s, NULL, 'ok', %s, 1, 'stop', 1800, 900, 1200)",
        (job, attempt, x.artifact(conn)),
    )
    x.settle(conn, job, attempt, "ok", x.artifact(conn), 1800, 900, reasoning=600)
    assert conn.execute(
        "SELECT reasoning_tokens, provider_reported_cents FROM explanation_attempt_results "
        "WHERE job_id = %s",
        (job,),
    ).fetchone() == (600, Decimal("0.0945"))


@pytest.mark.path("143", "rejection")
@pytest.mark.path("154", "rejection")
def test_an_outcome_label_must_agree_with_its_figures(conn):
    job = x.running_job(conn)["job"]
    _attempt_row(conn, job)
    with pytest.raises(CHECK, match="attempt_results_over_bound_label"):  # ok, over the bound
        with conn.transaction():
            _result_row(
                conn,
                job,
                1,
                input_tokens=2000,
                output_tokens=9000,
                provider_reported_cents=Decimal("0.7050"),
            )
    with pytest.raises(CHECK, match="attempt_results_over_bound_label"):  # over_bound, within it
        with conn.transaction():
            _result_row(conn, job, 1, outcome="over_bound")
    _result_row(conn, job, 1)
    assert x.count(conn, "explanation_attempt_results", "job_id = %s", (job,)) == 1


@pytest.mark.path("174", "rejection")
@pytest.mark.path("186", "rejection")
@pytest.mark.path("187", "rejection")
@pytest.mark.path("188", "rejection")
@pytest.mark.path("189", "rejection")
def test_usage_and_bodies_are_retained_where_they_exist(conn):
    job = x.running_job(conn)["job"]
    attempt = x.begin(conn, job, x.PRICE_REF)
    body = x.artifact(conn, b'{"catgory":"oops"')  # a malformed body is retained too
    settle = "SELECT settle_attempt(%s, %s, NULL, %s, %s, 1, 'stop', %s, %s, NULL)"
    x.refuses(
        conn, CHECK, "attempt_results_ok_has_usage", settle, (job, attempt, "ok", body, None, None)
    )
    x.refuses(
        conn,
        CHECK,
        "attempt_results_body_retained",
        settle,
        (job, attempt, "schema_violation", None, None, None),
    )
    x.refuses(
        conn,
        CHECK,
        "attempt_results_usage_has_body",
        settle,
        (job, attempt, "provider_error", None, 10, 10),
    )
    x.refuses(
        conn,
        CHECK,
        "attempt_results_timeout_has_no_body",
        settle,
        (job, attempt, "timeout", body, None, None),
    )
    x.refuses(
        conn,
        FK,
        "explanation_attempt_results_response_sha256_fkey",
        settle,
        (job, attempt, "invalid_output", x.sha(b"no artifact row"), None, None),
    )
    assert x.settle(conn, job, attempt, "schema_violation", body) == "reclaimed"
    stored = conn.execute(
        "SELECT a.payload_ref, a.byte_length FROM explanation_attempt_results r "
        "JOIN llm_response_artifacts a ON a.response_sha256 = r.response_sha256 WHERE r.job_id = %s",
        (job,),
    ).fetchone()
    assert stored == (x.ref_of(x.sha(b'{"catgory":"oops"')), 17)


def test_a_timeout_and_a_connect_failure_need_no_body(conn):
    for outcome in ("timeout", "provider_error"):
        job = x.running_job(conn)["job"]
        attempt = x.begin(conn, job, x.PRICE_REF)
        assert x.settle(conn, job, attempt, outcome, None) == "reclaimed"
        assert (
            x.count(
                conn,
                "explanation_attempt_results",
                "job_id = %s AND response_sha256 IS NULL",
                (job,),
            )
            == 1
        )


@pytest.mark.path("183", "rejection")
@pytest.mark.path("185", "rejection")
@pytest.mark.req("REP-03", level="foundation")
def test_retained_packets_and_artifacts_are_their_own_digest_and_append_only(conn):
    body = b'{"model":"openai/gpt-oss-120b","messages":[]}'
    x.refuses(
        conn,
        CHECK,
        "explanation_request_packets_canonical_bytes_check",
        "INSERT INTO explanation_request_packets (packet_sha256, canonical_bytes, tokenizer_ref, "
        "token_count, prompt_ref, schema_ref, model_ref, counted_at) "
        "VALUES (%s, 0, 't', 1, 'p', 's', 'm', now())",
        (x.sha(body),),
    )
    x.refuses(
        conn,
        psycopg.errors.GeneratedAlways,
        "payload_ref",
        "INSERT INTO explanation_request_packets (packet_sha256, payload_ref, canonical_bytes, "
        "tokenizer_ref, token_count, prompt_ref, schema_ref, model_ref, counted_at) "
        "VALUES (%s, 'sha256:00', 1, 't', 1, 'p', 's', 'm', now())",
        (x.sha(body),),
    )
    digest = x.packet(conn, body=body, tokens=len(body))
    ref, size = conn.execute(
        "SELECT payload_ref, canonical_bytes FROM explanation_request_packets WHERE packet_sha256 = %s",
        (digest,),
    ).fetchone()
    assert ref == x.ref_of(x.sha(body)) and size == len(body)  # re-hashing the bytes gives the key
    for table, key in (
        ("explanation_request_packets", "packet_sha256"),
        ("llm_response_artifacts", "response_sha256"),
    ):
        target = digest if table == "explanation_request_packets" else x.artifact(conn)
        x.refuses(
            conn,
            APPEND,
            "append-only",
            f"UPDATE {table} SET received_at = now() WHERE {key} = %s"
            if table == "llm_response_artifacts"
            else f"UPDATE {table} SET counted_at = now() WHERE {key} = %s",
            (target,),
        )
        x.refuses(conn, APPEND, "append-only", f"DELETE FROM {table} WHERE {key} = %s", (target,))


# --- reservations and settlements ---------------------------------------------------------------------


@pytest.mark.path("105", "rejection")
@pytest.mark.path("106", "rejection")
def test_a_reservation_is_its_attempts_bound_once(conn):
    job = x.running_job(conn)["job"]
    _attempt_row(conn, job)
    reserve = (
        "INSERT INTO budget_reservations (job_id, attempt_no, system_budget_ref, "
        "account_budget_ref, amount_cents, reserved_at, expires_at) "
        "VALUES (%s, 1, %s, %s, %s, now(), now() + interval '5 minutes')"
    )
    x.refuses(
        conn,
        FK,
        "budget_reservations_job_id_attempt_no_amount_cents_fkey",
        reserve,
        (job, x.SYSTEM_REF, x.ACCOUNT_REF, "0.1000"),
    )
    conn.execute(reserve, (job, x.SYSTEM_REF, x.ACCOUNT_REF, BOUND))
    x.refuses(
        conn,
        UNIQUE,
        "budget_reservations_job_id_attempt_no_key",
        reserve,
        (job, x.SYSTEM_REF, x.ACCOUNT_REF, BOUND),
    )
    assert x.count(conn, "budget_reservations", "job_id = %s", (job,)) == 1


SETTLE_ROW = (
    "INSERT INTO budget_reservation_settlements (reservation_id, amount_cents, job_id, "
    "attempt_no, disposition, provider_reported_cents, ledger_charge_cents, note, settled_at) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())"
)


def _reservation(conn) -> tuple[int, int, int]:
    job = x.running_job(conn)["job"]
    attempt = x.begin(conn, job, x.PRICE_REF)
    rid = conn.execute("SELECT id FROM budget_reservations WHERE job_id = %s", (job,)).fetchone()[0]
    return rid, job, attempt


@pytest.mark.path("107", "rejection")
@pytest.mark.path("108", "rejection")
@pytest.mark.path("124", "rejection")
@pytest.mark.path("151", "rejection")
def test_settlement_rows_obey_the_disposition_rule(conn):
    rid, job, attempt = _reservation(conn)
    x.refuses(
        conn,
        CHECK,
        "settlements_disposition_rule",
        SETTLE_ROW,
        (rid, BOUND, job, attempt, "reclaimed", None, "0", None),
    )
    x.refuses(
        conn,
        FK,
        "budget_reservation_settlements_reservation_id_amount_cents_fkey",
        SETTLE_ROW,
        (rid, "999", job, attempt, "reclaimed", None, "999", None),
    )
    x.refuses(
        conn,
        CHECK,
        "settlements_charge_within_reservation",
        SETTLE_ROW,
        (rid, BOUND, job, attempt, "reclaimed", None, "0.9000", None),
    )
    x.refuses(
        conn,
        CHECK,
        "settlements_disposition_rule",
        SETTLE_ROW,  # reclaimed with a figure
        (rid, BOUND, job, attempt, "reclaimed", "0.1000", BOUND, None),
    )
    conn.execute(SETTLE_ROW, (rid, BOUND, job, attempt, "reclaimed", None, BOUND, None))
    x.refuses(
        conn,
        UNIQUE,
        "budget_reservation_settlements_pkey",
        SETTLE_ROW,
        (rid, BOUND, job, attempt, "reclaimed", None, BOUND, None),
    )
    assert x.count(conn, "budget_reservation_settlements", "reservation_id = %s", (rid,)) == 1


@pytest.mark.path("150", "rejection")
@pytest.mark.path("152", "rejection")
def test_a_capped_settlement_preserves_the_true_figure(conn):
    rid, job, attempt = _reservation(conn)
    _result_row(
        conn,
        job,
        attempt,
        outcome="over_bound",
        input_tokens=2000,
        output_tokens=9000,
        provider_reported_cents=Decimal("0.7050"),
    )
    x.refuses(
        conn,
        CHECK,
        "settlements_disposition_rule",
        SETTLE_ROW,  # no note
        (rid, BOUND, job, attempt, "capped", "0.7050", BOUND, None),
    )
    x.refuses(
        conn,
        CHECK,
        "settlements_charge_within_reservation",
        SETTLE_ROW,  # relabelled
        (rid, BOUND, job, attempt, "capped", "0.7050", "0.7050", "n"),
    )
    x.refuses(
        conn,
        FK,
        "budget_reservation_settlement_job_id_attempt_no_provider_r_fkey",
        SETTLE_ROW,
        (rid, BOUND, job, attempt, "capped", "0.8000", BOUND, "n"),
    )
    conn.execute(SETTLE_ROW, (rid, BOUND, job, attempt, "capped", "0.7050", BOUND, "n"))
    gap = conn.execute(
        "SELECT provider_reported_cents - ledger_charge_cents FROM budget_reservation_settlements "
        "WHERE reservation_id = %s",
        (rid,),
    ).fetchone()[0]
    assert gap == Decimal("0.3640")  # A-32: the knowingly understated amount


@pytest.mark.req("VAL-03", level="foundation")
def test_a31_an_over_bound_response_is_recorded_charged_at_the_bound_and_faults_the_budget(conn):
    job = x.running_job(conn)["job"]
    attempt = x.begin(conn, job, x.PRICE_REF)
    assert x.settle(conn, job, attempt, "ok", x.artifact(conn), 2000, 9000) == "capped"
    assert conn.execute(
        "SELECT outcome, exceeds_bound, provider_reported_cents FROM explanation_attempt_results "
        "WHERE job_id = %s",
        (job,),
    ).fetchone() == ("over_bound", True, Decimal("0.7050"))
    for ref in (x.SYSTEM_REF, x.ACCOUNT_REF):
        assert x.ledger(conn, ref)[:2] == (Decimal(0), BOUND)
        assert x.ledger(conn, ref)[3] == "capped_underrecorded"


@pytest.mark.path("155", "rejection")
def test_no_explanation_rests_on_an_over_bound_attempt(conn):
    built = x.running_job(conn)
    job = built["job"]
    good = x.ok_attempt(conn, job, x.PRICE_REF)
    bad = x.begin(conn, job, x.PRICE_REF)
    x.settle(conn, job, bad, "ok", x.artifact(conn), 2000, 9000)  # recorded over_bound
    x.refuses(
        conn,
        FK,
        "explanations_job_id_attempt_no_is_ok_fkey",
        "SELECT commit_explanation(%s, NULL, %s, 'unresolved', NULL, 'n', '[]'::jsonb)",
        (job, bad),
    )
    x.commit(conn, job, good, citations=built["items"][:1])
    assert conn.execute(
        "SELECT attempt_no FROM explanations WHERE job_id = %s", (job,)
    ).fetchone() == (good,)


@pytest.mark.path("153", "rejection")
def test_a_faulted_ledger_admits_no_reservation_until_reconciled(conn):
    job = x.running_job(conn)["job"]
    x.settle(conn, job, x.begin(conn, job, x.PRICE_REF), "ok", x.artifact(conn), 2000, 9000)
    nxt = x.running_job(conn)["job"]
    x.refuses(conn, STATE, "unreconciled fault", BEGIN_SQL, (nxt, x.sha(b"r"), x.PRICE_REF))
    conn.execute("UPDATE budget_ledger SET fault_state = 'reconciling'")
    x.refuses(conn, STATE, "unreconciled fault", BEGIN_SQL, (nxt, x.sha(b"r"), x.PRICE_REF))
    conn.execute(
        "UPDATE budget_ledger SET fault_state = 'none' WHERE budget_ref = %s", (x.SYSTEM_REF,)
    )
    x.refuses(conn, STATE, "acc-system=reconciling", BEGIN_SQL, (nxt, x.sha(b"r"), x.PRICE_REF))
    conn.execute("UPDATE budget_ledger SET fault_state = 'none'")
    x.begin(conn, nxt, x.PRICE_REF)
    assert x.count(conn, "budget_reservations", "job_id = %s", (nxt,)) == 1


# --- the ledgers --------------------------------------------------------------------------------------


@pytest.mark.path("92", "rejection")
@pytest.mark.req("VAL-05", level="foundation")
def test_a_reservation_beyond_the_cap_is_refused_before_any_call(fresh_db):
    with _conn(fresh_db, system_cap="0.5", account_cap="1000") as conn:
        job = x.running_job(conn)["job"]
        x.begin(conn, job, x.PRICE_REF)
        nxt = x.running_job(conn)["job"]
        x.refuses(
            conn, CHECK, "budget_ledger_within_cap", BEGIN_SQL, (nxt, x.sha(b"r"), x.PRICE_REF)
        )
        assert x.count(conn, "explanation_attempts", "job_id = %s", (nxt,)) == 0
        assert x.ledger(conn, x.SYSTEM_REF)[0] == BOUND


@pytest.mark.path("111", "rejection")
def test_the_account_cap_bites_while_the_system_ledger_has_room(fresh_db):
    with _conn(fresh_db, system_cap="1000", account_cap="0.5") as conn:
        job = x.running_job(conn)["job"]
        x.begin(conn, job, x.PRICE_REF)
        nxt = x.running_job(conn)["job"]
        x.refuses(
            conn, CHECK, "budget_ledger_within_cap", BEGIN_SQL, (nxt, x.sha(b"r"), x.PRICE_REF)
        )
        reserved, _, cap, _ = x.ledger(conn, x.SYSTEM_REF)
        assert reserved + BOUND <= cap  # the system ledger alone would have admitted it


@pytest.mark.path("129", "rejection")
@pytest.mark.path("130", "rejection")
@pytest.mark.req("RES-01", level="foundation")
def test_the_daily_allowance_is_a_row_per_day_with_its_own_cap(fresh_db):
    with _conn(fresh_db, daily=1) as conn:
        job = x.running_job(conn)["job"]
        x.begin(conn, job, x.PRICE_REF)
        nxt = x.running_job(conn)["job"]
        x.refuses(
            conn, CHECK, "budget_daily_usage_within_cap", BEGIN_SQL, (nxt, x.sha(b"r"), x.PRICE_REF)
        )
        x.refuses(
            conn,
            UNIQUE,
            "budget_daily_usage_pkey",
            "INSERT INTO budget_daily_usage (budget_ref, utc_date, calls_cap, created_at) "
            "SELECT budget_ref, utc_date, 5, now() FROM budget_daily_usage LIMIT 1",
        )
        # A-26: a new day is a new row, and yesterday's usage survives
        conn.execute("SELECT reserve_on_ledger(%s, 0.0001, '2099-01-01')", (x.SYSTEM_REF,))
        assert conn.execute(
            "SELECT utc_date::text, calls_used FROM budget_daily_usage WHERE budget_ref = %s "
            "ORDER BY utc_date",
            (x.SYSTEM_REF,),
        ).fetchall()[-1] == ("2099-01-01", 1)
        assert x.count(conn, "budget_daily_usage", "budget_ref = %s", (x.SYSTEM_REF,)) == 2


def test_a25_the_worst_case_the_bound_allows_lands_exactly_on_the_cap(fresh_db):
    with _conn(fresh_db, system_cap=str(BOUND), account_cap=str(BOUND)) as conn:
        job = x.running_job(conn)["job"]
        attempt = x.begin(conn, job, x.PRICE_REF)
        assert x.settle(conn, job, attempt, "ok", x.artifact(conn), 2000 + 256, 4096) == "settled"
        assert x.ledger(conn, x.SYSTEM_REF)[:3] == (Decimal(0), BOUND, BOUND)
        nxt = x.running_job(conn)["job"]
        x.refuses(
            conn, CHECK, "budget_ledger_within_cap", BEGIN_SQL, (nxt, x.sha(b"r"), x.PRICE_REF)
        )


@pytest.mark.req("RES-01", level="foundation")
def test_a8b_an_expired_reservation_is_reclaimed_at_its_full_amount(conn):
    job = x.running_job(conn)["job"]
    attempt = x.begin(conn, job, x.PRICE_REF)
    assert conn.execute("SELECT reclaim_expired_reservations(now())").fetchone() == (0,)
    assert conn.execute(
        "SELECT reclaim_expired_reservations(now() + interval '1 hour')"
    ).fetchone() == (1,)
    assert conn.execute(
        "SELECT disposition, ledger_charge_cents, provider_reported_cents "
        "FROM budget_reservation_settlements WHERE job_id = %s",
        (job,),
    ).fetchone() == ("reclaimed", BOUND, None)
    assert conn.execute(
        "SELECT outcome, response_sha256 FROM explanation_attempt_results WHERE job_id = %s AND "
        "attempt_no = %s",
        (job, attempt),
    ).fetchone() == ("timeout", None)
    assert x.ledger(conn, x.ACCOUNT_REF)[:2] == (Decimal(0), BOUND)  # charged, never released
    assert conn.execute(
        "SELECT state, retry_count FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone() == ("queued", 1)


@pytest.mark.req("RES-01", level="foundation")
def test_a8_settling_moves_both_ledgers_from_reserved_to_spent(conn):
    job = x.running_job(conn)["job"]
    attempt = x.begin(conn, job, x.PRICE_REF)
    for ref in (x.SYSTEM_REF, x.ACCOUNT_REF):
        assert x.ledger(conn, ref)[:2] == (BOUND, Decimal(0))
    assert x.settle(conn, job, attempt, "ok", x.artifact(conn), 1800, 900) == "settled"
    for ref in (x.SYSTEM_REF, x.ACCOUNT_REF):
        assert x.ledger(conn, ref)[:2] == (Decimal(0), Decimal("0.0945"))


@pytest.mark.path("128", "rejection")
def test_a_price_is_never_edited(conn):
    x.refuses(conn, APPEND, "append-only", "UPDATE llm_prices SET input_cents_per_mtok = 1")
    x.refuses(conn, APPEND, "append-only", "DELETE FROM llm_prices")
    x.price(conn, ref="groq-test-p3", in_rate="16")  # a change is a new price_ref
    assert x.count(conn, "llm_prices") == 2


# --- races: two real connections, the second blocked on the first's lock ----------------------------------


def _two_running_jobs(url, **ledger_kw) -> tuple[int, int]:
    with _conn(url, **ledger_kw) as conn:
        return x.running_job(conn)["job"], x.running_job(conn)["job"]


def _race_two_reservations(url, a_job, b_job):
    first = Worker(url, BEGIN_SQL, (a_job, x.sha(b"a"), x.PRICE_REF)).run_now()
    assert first.error is None
    second = Worker(url, BEGIN_SQL, (b_job, x.sha(b"b"), x.PRICE_REF)).start()
    wait_until_blocked(url, second.pid)
    first.commit()
    second.join()
    second.rollback()
    first.close(), second.close()
    return second.error


@pytest.mark.path("92", "race")
def test_race_concurrent_reservations_cannot_overspend(fresh_db):
    a, b = _two_running_jobs(fresh_db, system_cap="0.5")
    error = _race_two_reservations(fresh_db, a, b)
    assert isinstance(error, CHECK) and "budget_ledger_within_cap" in str(error)
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        assert x.ledger(conn, x.SYSTEM_REF)[0] == BOUND
        assert x.count(conn, "budget_reservations") == 1


@pytest.mark.path("111", "race")
def test_race_the_account_cap_serialises_concurrent_reservations(fresh_db):
    a, b = _two_running_jobs(fresh_db, account_cap="0.5")
    error = _race_two_reservations(fresh_db, a, b)
    assert isinstance(error, CHECK) and "budget_ledger_within_cap" in str(error)
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        assert x.ledger(conn, x.ACCOUNT_REF)[0] == BOUND


@pytest.mark.path("129", "race")
def test_race_the_day_row_counts_one_call_not_two(fresh_db):
    a, b = _two_running_jobs(fresh_db, daily=1)
    error = _race_two_reservations(fresh_db, a, b)
    assert isinstance(error, CHECK) and "budget_daily_usage_within_cap" in str(error)
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        assert conn.execute(
            "SELECT sum(calls_used) FROM budget_daily_usage WHERE budget_ref = %s", (x.SYSTEM_REF,)
        ).fetchone() == (1,)


@pytest.mark.path("130", "race")
def test_race_two_first_calls_of_a_day_converge_on_one_row(fresh_db):
    with _conn(fresh_db):
        pass
    sql = "SELECT reserve_on_ledger(%s, 0.0001, '2099-02-02')"
    first = Worker(fresh_db, sql, (x.SYSTEM_REF,)).run_now()
    second = Worker(fresh_db, sql, (x.SYSTEM_REF,)).start()
    wait_until_blocked(fresh_db, second.pid)
    first.commit()
    second.join()
    second.commit()
    first.close(), second.close()
    assert second.error is None
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        assert conn.execute(
            "SELECT count(*), sum(calls_used) FROM budget_daily_usage WHERE utc_date = '2099-02-02'"
        ).fetchone() == (1, 2)


@pytest.mark.path("153", "race")
def test_race_a_reservation_during_an_over_bound_settlement_is_refused(fresh_db):
    """A-34: the guard locks the ledger rows unconditionally, so B waits for A's fault."""
    with _conn(fresh_db) as conn:
        job = x.running_job(conn)["job"]
        attempt = x.begin(conn, job, x.PRICE_REF)
        body = x.artifact(conn)
        nxt = x.running_job(conn)["job"]
    settle = Worker(
        fresh_db,
        "SELECT settle_attempt(%s, %s, NULL, 'ok', %s, 1, 'stop', 2000, 9000, NULL)",
        (job, attempt, body),
    ).run_now()
    assert settle.error is None
    reserve = Worker(fresh_db, BEGIN_SQL, (nxt, x.sha(b"b"), x.PRICE_REF)).start()
    wait_until_blocked(fresh_db, reserve.pid)
    settle.commit()
    reserve.join()
    reserve.rollback()
    settle.close(), reserve.close()
    assert isinstance(reserve.error, STATE) and "unreconciled fault" in str(reserve.error)
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        assert x.count(conn, "budget_reservations", "job_id = %s", (nxt,)) == 0
