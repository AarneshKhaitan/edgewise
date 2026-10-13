"""MR-A privileges, internal identity, and the record's DDL applied as written.

WAVE-04-ACCEPTANCE §2.2 (decisions 1, 2, 5), §6.0, §15 item 11, §17; paths 88, 89, 90, 206;
criteria A-49 and B-7.
"""

from __future__ import annotations

import psycopg
import pytest

from app.models.integrity import APP_PRIVILEGES, APP_ROLE, WORKER_PRIVILEGES, WORKER_ROLE
from app.models.sql_script import split_statements
from tests.support import explain as x
from tests.support import record_ddl
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("RES-01", "REP-03", level="foundation"),
]

CHECK, UNIQUE = psycopg.errors.CheckViolation, psycopg.errors.UniqueViolation
DENIED = psycopg.errors.InsufficientPrivilege
MR_A_TABLES = set(record_ddl.created_objects(record_ddl.mr_a_script())) & set(APP_PRIVILEGES)
DEFINERS = {
    "assert_capability",
    "create_live_explanation_job",
    "bind_job_evidence",
    "transition_explanation_job",
    "reserve_on_ledger",
    "begin_attempt",
    "settle_attempt",
    "reclaim_expired_reservations",
    "commit_explanation",
    "evidence_items_of_unbound_snapshot",
}
WORKER_EXECUTES = {
    "create_live_explanation_job",
    "bind_job_evidence",
    "transition_explanation_job",
    "begin_attempt",
    "settle_attempt",
    "reclaim_expired_reservations",
    "commit_explanation",
}


@pytest.fixture
def conn(fresh_db):
    with psycopg.connect(fresh_db, autocommit=True) as c:
        yield c


# --- internal identity (A-49) ---------------------------------------------------------------------


@pytest.mark.path("206", "rejection")
def test_a49_kind_decides_identity_in_both_directions(conn):
    insert = (
        "INSERT INTO analysts (analyst_kind, system_key, clerk_user_id, state, created_at, "
        "activated_at) VALUES (%s, %s, %s, 'active', now(), now())"
    )
    for kind, system_key, clerk in (
        ("system", "s2", "user_1"),
        ("system", None, None),
        ("human", None, None),
        ("human", "s3", "user_2"),
    ):
        x.refuses(conn, CHECK, "analysts_kind_identity", insert, (kind, system_key, clerk))
    x.human(conn)
    assert x.count(conn, "analysts") == 2


@pytest.mark.path("89", "rejection")
def test_a49_one_system_analyst_and_unique_identities(conn):
    insert = (
        "INSERT INTO analysts (analyst_kind, system_key, clerk_user_id, state, created_at, "
        "activated_at) VALUES (%s, %s, %s, 'active', now(), now())"
    )
    x.refuses(conn, UNIQUE, "uq_one_system_analyst", insert, ("system", "another", None))
    x.refuses(conn, UNIQUE, "analysts_system_key_key", insert, ("system", "system", None))
    conn.execute(insert, ("human", None, "user_abc"))
    x.refuses(conn, UNIQUE, "analysts_clerk_user_id_key", insert, ("human", None, "user_abc"))
    conn.execute(insert, ("human", None, "user_def"))
    assert x.count(conn, "analysts") == 3
    assert x.count(conn, "analysts", "analyst_kind = 'system' AND system_key = 'system'") == 1


@pytest.mark.path("88", "rejection")
def test_a49_a_privileged_analyst_is_an_active_human(conn):
    x.refuses(
        conn,
        CHECK,
        "analysts_privileged_is_active_human",
        "UPDATE analysts SET is_privileged = true WHERE analyst_kind = 'system'",
    )
    pending = x.human(conn, state="pending")
    x.refuses(
        conn,
        CHECK,
        "analysts_privileged_is_active_human",
        "UPDATE analysts SET is_privileged = true WHERE id = %s",
        (pending,),
    )
    x.human(conn, privileged=True)
    assert x.count(conn, "analysts", "is_privileged") == 1


@pytest.mark.path("90", "rejection")
@pytest.mark.req("DATA-01", level="foundation")
def test_b7_neither_application_role_writes_analysts(conn):
    target = x.human(conn)
    for role in (APP_ROLE, WORKER_ROLE):
        conn.execute(f"SET ROLE {role}")
        try:
            for sql in (
                "UPDATE analysts SET is_privileged = true WHERE id = %s",
                "DELETE FROM analysts WHERE id = %s",
                (
                    "INSERT INTO analysts (analyst_kind, clerk_user_id, state, created_at) "
                    "SELECT 'human', 'user_x' || %s, 'pending', now()"
                ),
            ):
                x.refuses(conn, DENIED, "permission denied", sql, (target,))
            assert x.count(conn, "analysts") == 2  # SELECT is still granted
        finally:
            conn.execute("RESET ROLE")
    assert conn.execute(
        "SELECT is_privileged FROM analysts WHERE id = %s", (target,)
    ).fetchone() == (False,)


# --- grants and definer hardening (record §2.2, decision 2) ----------------------------------------------


def _grants(conn, role: str) -> dict[str, set[str]]:
    granted: dict[str, set[str]] = {}
    for table, privilege in conn.execute(
        "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
        "WHERE grantee = %s AND table_schema = 'public'",
        (role,),
    ).fetchall():
        granted.setdefault(table, set()).add(privilege)
    return granted


def test_the_worker_holds_exactly_its_declared_privileges(conn):
    assert _grants(conn, WORKER_ROLE) == {t: set(p) for t, p in WORKER_PRIVILEGES.items()}
    app = _grants(conn, APP_ROLE)
    assert {t: app.get(t) for t in MR_A_TABLES} == {t: {"SELECT"} for t in MR_A_TABLES}
    role = conn.execute(
        "SELECT rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles "
        "WHERE rolname = %s",
        (WORKER_ROLE,),
    ).fetchone()
    assert role == (False, False, False, False, False)


def test_every_mr_a_definer_pins_its_search_path_and_is_executed_only_by_the_worker(conn):
    rows = conn.execute(
        "SELECT p.proname, p.prosecdef, p.proconfig, pg_get_userbyid(p.proowner), "
        "has_function_privilege('public', p.oid, 'EXECUTE'), "
        "has_function_privilege(%s, p.oid, 'EXECUTE'), has_function_privilege(%s, p.oid, 'EXECUTE') "
        "FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.proname = ANY(%s)",
        (APP_ROLE, WORKER_ROLE, sorted(DEFINERS)),
    ).fetchall()
    assert {r[0] for r in rows} == DEFINERS
    for name, secdef, config, owner, public, app, worker in rows:
        assert secdef, name
        assert config == ["search_path=pg_catalog, public"], (name, config)
        assert owner not in (APP_ROLE, WORKER_ROLE), name
        assert not public and not app, name
        assert worker == (name in WORKER_EXECUTES), name


def test_the_worker_runs_a_live_job_through_the_procedures_alone(conn):
    x.money_world(conn)
    episode = x.episode_revision(conn)
    conn.execute(f"SET ROLE {WORKER_ROLE}")
    try:
        job = x.live_job(conn, episode=episode)
        item = x.evidence_item(conn)[0]
        snap = x.snapshot(conn, [item])
        conn.execute("SELECT bind_job_evidence(%s, %s, %s)", (job, snap, x.packet(conn)))
        x.transition(conn, job, "running")
        attempt = x.ok_attempt(conn, job, x.PRICE_REF)
        x.commit(conn, job, attempt, citations=[item])
        x.refuses(
            conn,
            DENIED,
            "permission denied",
            "UPDATE explanation_jobs SET prompt_ref = 'x' WHERE id = %s",
            (job,),
        )
        x.refuses(conn, DENIED, "permission denied", "UPDATE budget_ledger SET cap_cents = 1")
    finally:
        conn.execute("RESET ROLE")
    assert conn.execute("SELECT state FROM explanation_jobs WHERE id = %s", (job,)).fetchone() == (
        "done",
    )


# --- the record's own DDL, applied (§15, item 11) --------------------------------------------------------


def test_the_migration_executes_the_records_section_17_verbatim():
    import importlib.util

    from tests.support.db import ROOT

    path = ROOT / "app" / "models" / "alembic" / "versions" / "0017_explanation_layer.py"
    spec = importlib.util.spec_from_file_location("m0017", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SCRIPT.strip() == record_ddl.mr_a_script().strip()


def test_the_narrative_quotes_section_17_for_every_mr_a_object():
    canonical = record_ddl.created_objects(record_ddl.mr_a_script())
    checked = 0
    for statement in record_ddl.narrative_statements():
        name = next(iter(record_ddl.created_objects(statement)))
        if name not in canonical:
            continue
        is_table = statement.upper().startswith("CREATE TABLE")
        assert record_ddl.normalize(
            statement, drop_constraint_names=is_table
        ) == record_ddl.normalize(canonical[name], drop_constraint_names=is_table), (
            f"record narrative for {name} differs from §17"
        )
        checked += 1
    assert checked >= 20  # every MR-A table and function the narrative quotes


def _catalog(url: str) -> dict:
    with connect(url, autocommit=True) as c:
        q = lambda sql: sorted(tuple(r) for r in c.execute(sql).fetchall())
        return {
            "columns": q(
                "SELECT table_name, column_name, data_type, is_nullable, column_default, "
                "generation_expression FROM information_schema.columns WHERE table_schema = 'public'"
            ),
            "constraints": q(
                "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE connamespace = 'public'::regnamespace"
            ),
            "indexes": q("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'"),
            "triggers": q(
                "SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal"
            ),
            "functions": q(
                "SELECT proname, pg_get_function_identity_arguments(oid), prosrc, prosecdef, "
                "coalesce(array_to_string(proconfig, ','), '') FROM pg_proc "
                "WHERE pronamespace = 'public'::regnamespace"
            ),
            "table_grants": q(
                "SELECT grantee, table_name, privilege_type FROM information_schema.role_table_grants "
                "WHERE table_schema = 'public' AND grantee IN ('edgewise_app', 'edgewise_worker')"
            ),
            "routine_grants": q(
                "SELECT grantee, routine_name FROM information_schema.routine_privileges "
                "WHERE routine_schema = 'public' AND grantee IN ('PUBLIC', 'edgewise_app', "
                "'edgewise_worker')"
            ),
            "seeds": q(
                "SELECT 'analyst', analyst_kind || ':' || coalesce(system_key, '') FROM analysts "
                "UNION ALL SELECT 'transition', from_state || '->' || to_state "
                "FROM explanation_job_transitions"
            ),
        }


@pytest.mark.req("DATA-01", level="foundation")
def test_the_records_ddl_applied_to_an_empty_database_equals_the_migration(database_at):
    """Record §15 item 11: §17 applied to the branch-point head yields 0017's catalog exactly."""
    from_record = database_at("0016_feed_health")
    with connect(from_record) as c, c.transaction():
        for statement in split_statements(record_ddl.mr_a_script()):
            c.execute(statement)
    migrated = database_at("0017_explanation_layer")
    record_catalog, migration_catalog = _catalog(from_record), _catalog(migrated)
    for part, rows in migration_catalog.items():
        assert record_catalog[part] == rows, f"{part} differs between the record and 0017"
