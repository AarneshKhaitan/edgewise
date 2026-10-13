"""The MR-C migration is the record's §18, verbatim, and §18 applied to 0017 is 0018 (record §15, item 11).

Also the role model the appendix establishes: one NOLOGIN owner of every application object, no
CREATE on the schema for anyone else, and every MR-C procedure's EXECUTE held only by its role.
"""

from __future__ import annotations

import importlib.util

import pytest

from app.models.sql_script import split_statements
from tests.integration.wave4.test_privileges_and_record import _catalog
from tests.support import record_ddl
from tests.support.db import ROOT, connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DATA-01", level="foundation")]

APP_PROCEDURES = {"create_backtest_run", "create_eval_dataset", "freeze_eval_dataset"}
WORKER_PROCEDURES = {
    "start_backtest_run",
    "acquire_run_lease",
    "terminalize_run",
    "create_run_explanation_job",
    "bind_job_evidence",
    "bind_case",
    "record_case_result",
    "record_backtest_result",
}


def test_the_migration_executes_the_records_section_18_verbatim():
    path = ROOT / "app" / "models" / "alembic" / "versions" / "0018_evaluation_layer.py"
    spec = importlib.util.spec_from_file_location("m0018", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SCRIPT.strip() == record_ddl.mr_c_script().strip()


def test_the_narrative_quotes_section_18_for_every_mr_c_table():
    canonical = record_ddl.created_objects(record_ddl.mr_c_script())
    checked = 0
    for statement in record_ddl.narrative_statements():
        if not statement.upper().startswith("CREATE TABLE"):
            continue
        name = next(iter(record_ddl.created_objects(statement)))
        if name not in canonical:
            continue
        assert record_ddl.normalize(statement, drop_constraint_names=True) == record_ddl.normalize(
            canonical[name], drop_constraint_names=True
        ), f"record narrative for {name} differs from §18"
        checked += 1
    assert checked >= 7


def _owners(url: str) -> list[tuple]:
    with connect(url, autocommit=True) as c:
        return sorted(
            tuple(r)
            for r in c.execute(
                "SELECT c.relname, pg_get_userbyid(c.relowner) FROM pg_class c "
                "WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'v', 'S') "
                "UNION ALL SELECT p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')', "
                "pg_get_userbyid(p.proowner) FROM pg_proc p "
                "WHERE p.pronamespace = 'public'::regnamespace"
            ).fetchall()
        )


def test_the_records_section_18_applied_to_0017_equals_the_migration(database_at):
    from_record = database_at("0017_explanation_layer")
    with connect(from_record) as c, c.transaction():
        for statement in split_statements(record_ddl.mr_c_script()):
            c.execute(statement)
    migrated = database_at("0018_evaluation_layer")
    record_catalog, migration_catalog = _catalog(from_record), _catalog(migrated)
    for part, rows in migration_catalog.items():
        assert record_catalog[part] == rows, f"{part} differs between the record and 0018"
    assert _owners(from_record) == _owners(migrated)


def test_the_owner_role_holds_everything_and_nobody_else_creates(database_at):
    with connect(database_at("head"), autocommit=True) as c:
        owners = {
            owner for name, owner in _owners(database_at("head")) if name != "alembic_version"
        }
        extension = {
            r[0]
            for r in c.execute(
                "SELECT p.proname FROM pg_proc p JOIN pg_depend d ON d.objid = p.oid "
                "AND d.deptype = 'e' WHERE p.pronamespace = 'public'::regnamespace"
            ).fetchall()
        }
        assert owners - {"postgres"} == {"edgewise_owner"}
        stray = [
            name
            for name, owner in _owners(database_at("head"))
            if owner != "edgewise_owner"
            and name != "alembic_version"
            and name.split("(")[0] not in extension
        ]
        assert stray == []
        assert c.execute(
            "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'edgewise_owner'"
        ).fetchone() == (False,)
        for role in ("edgewise_app", "edgewise_worker", "public"):
            assert c.execute(
                "SELECT has_schema_privilege(%s, 'public', 'CREATE')", (role,)
            ).fetchone() == (False,), role
        grants = {
            (grantee, routine)
            for grantee, routine in c.execute(
                "SELECT grantee, routine_name FROM information_schema.routine_privileges "
                "WHERE routine_schema = 'public' AND grantee IN ('PUBLIC', 'edgewise_app', "
                "'edgewise_worker') AND routine_name = ANY(%s)",
                (sorted(APP_PROCEDURES | WORKER_PROCEDURES),),
            ).fetchall()
        }
    assert grants == {("edgewise_app", p) for p in APP_PROCEDURES} | {
        ("edgewise_worker", p) for p in WORKER_PROCEDURES
    }
