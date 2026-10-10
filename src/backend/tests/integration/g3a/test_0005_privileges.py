"""Revision 0005 and core/privilege.py (B-12).

The application role cannot TRUNCATE, DELETE sessions, disable a trigger, DROP, or write
providers. These run as the real role (SET ROLE edgewise_app), so a refusal is PostgreSQL's
privilege check and not a stand-in for it. Positive tests run a whole session lifecycle as
the same role, because a role that is too weak to do its job is a defect too.
"""

import uuid
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest

from app.core.config import Settings
from app.core.privilege import (
    PrivilegeSeparationError,
    assert_at_startup,
    assert_privilege_separation,
    privilege_violations,
)
from app.models.integrity import APP_PRIVILEGES, APP_ROLE
from tests.support import rows
from tests.support.db import connect, run_alembic

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "SEC-07", level="foundation"),
]

REV = "0005_privilege_separation"
INSUFFICIENT = psycopg.errors.InsufficientPrivilege
# This module exercises revision 0005 specifically; venue access is added by 0006.
TABLES = sorted(
    table
    for table in APP_PRIVILEGES
    if table
    in {
        "collection_sessions",
        "poll_attempts",
        "poll_attempt_results",
        "poll_responses",
        "providers",
    }
)
REVISION_PRIVILEGES = {table: APP_PRIVILEGES[table] for table in TABLES}


@pytest.fixture(scope="module")
def url(database_at) -> str:
    return database_at(REV)


@pytest.fixture
def owner(url):
    with connect(url, autocommit=True) as c:
        yield c


@pytest.fixture
def app(url):
    with connect(url, autocommit=True) as c:
        c.execute(f"SET ROLE {APP_ROLE}")
        yield c


# --- the role and its grants ---------------------------------------------------------------------


def test_the_role_exists_and_cannot_log_in_or_do_anything_administrative(owner):
    row = owner.execute(
        "SELECT rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication "
        "FROM pg_roles WHERE rolname = %s",
        (APP_ROLE,),
    ).fetchone()
    assert row == (False, False, False, False, False, False)


def test_grants_equal_the_declared_policy_exactly(owner):
    granted: dict[str, set[str]] = {}
    for table, privilege in owner.execute(
        "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
        "WHERE grantee = %s AND table_schema = 'public'",
        (APP_ROLE,),
    ).fetchall():
        granted.setdefault(table, set()).add(privilege)
    views = {"session_capture_counts"}
    assert {t: p for t, p in granted.items() if t not in views} == {
        t: set(p) for t, p in REVISION_PRIVILEGES.items()
    }
    assert granted["session_capture_counts"] == {"SELECT"}


def test_the_application_role_passes_the_startup_assertion(app):
    assert privilege_violations(app) == []
    assert_privilege_separation(app)


def test_the_owner_fails_the_startup_assertion_and_says_why(owner):
    violations = privilege_violations(owner)
    text = "\n".join(violations)
    assert "has superuser" in text
    assert "owner of collection_sessions" in text
    assert "holds TRUNCATE on poll_responses" in text
    with pytest.raises(PrivilegeSeparationError, match="does not hold"):
        assert_privilege_separation(owner)


def test_a_table_with_no_declared_policy_is_a_violation(url, owner):
    owner.execute("CREATE TABLE undeclared_thing (id int)")
    try:
        owner.execute(f"GRANT SELECT ON undeclared_thing TO {APP_ROLE}")
        owner.execute(f"SET ROLE {APP_ROLE}")
        assert any("undeclared_thing has no entry" in v for v in privilege_violations(owner))
    finally:
        owner.execute("RESET ROLE")
        owner.execute("DROP TABLE undeclared_thing")


# --- B-12: what the application role cannot do -----------------------------------------------------


@pytest.mark.path("22", "rejection")
@pytest.mark.parametrize("table", TABLES)
def test_path_22_truncate_is_refused_on_every_relation(app, table):
    with pytest.raises(INSUFFICIENT, match="permission denied"):
        app.execute(f"TRUNCATE {table}")
    with pytest.raises(INSUFFICIENT):
        app.execute(f"TRUNCATE {table} CASCADE")


@pytest.mark.parametrize("table", TABLES)
def test_delete_is_refused_on_every_relation(app, table):
    with pytest.raises(INSUFFICIENT, match="permission denied"):
        app.execute(f"DELETE FROM {table}")


def test_session_delete_is_refused_even_for_a_planned_session(app, owner):
    sid = rows.new_session(owner, "planned")  # the trigger would allow it: privilege stops it first
    with pytest.raises(INSUFFICIENT):
        app.execute("DELETE FROM collection_sessions WHERE id = %s", (sid,))


@pytest.mark.parametrize("table", TABLES)
def test_a_trigger_cannot_be_disabled(app, table):
    with pytest.raises(INSUFFICIENT, match="must be owner"):
        app.execute(f"ALTER TABLE {table} DISABLE TRIGGER ALL")


def test_a_trigger_cannot_be_dropped_or_replaced(app):
    with pytest.raises(INSUFFICIENT, match="must be owner"):
        app.execute("DROP TRIGGER poll_attempts_append_only ON poll_attempts")
    with pytest.raises(INSUFFICIENT, match="must be owner"):
        app.execute("DROP FUNCTION assert_session_active() CASCADE")


@pytest.mark.parametrize("table", TABLES)
def test_a_relation_cannot_be_dropped_or_altered(app, table):
    with pytest.raises(INSUFFICIENT, match="must be owner"):
        app.execute(f"DROP TABLE {table}")
    with pytest.raises(INSUFFICIENT, match="must be owner"):
        app.execute(f"ALTER TABLE {table} ADD COLUMN sneaky int")


def test_a_table_cannot_be_created(app):
    with pytest.raises(INSUFFICIENT):
        app.execute("CREATE TABLE sneaky (id int)")


@pytest.mark.path("22c", "rejection")
def test_path_22c_providers_cannot_be_written_by_the_application_role(app, owner):
    pid = rows.new_provider(owner)
    with pytest.raises(INSUFFICIENT):
        app.execute("INSERT INTO providers (slug, display_name, domain) VALUES ('x', 'x', 'x')")
    with pytest.raises(INSUFFICIENT):
        app.execute("UPDATE providers SET display_name = 'renamed' WHERE id = %s", (pid,))
    with pytest.raises(INSUFFICIENT):
        app.execute("DELETE FROM providers WHERE id = %s", (pid,))
    assert app.execute("SELECT count(*) FROM providers WHERE id = %s", (pid,)).fetchone()[0] == 1


@pytest.mark.parametrize("table", ["poll_attempts", "poll_attempt_results", "poll_responses"])
def test_raw_capture_cannot_be_updated_even_before_the_trigger_is_asked(app, table):
    with pytest.raises(INSUFFICIENT):
        app.execute(f"UPDATE {table} SET session_id = session_id")


# --- and what it must be able to do ------------------------------------------------------------------


def test_the_application_role_can_run_a_whole_session_lifecycle(app, owner):
    """The triggers take FOR SHARE, which needs UPDATE on the session: prove the role suffices."""
    pid = rows.new_provider(owner)
    sid = rows.new_session(app, "active")
    aid = rows.new_attempt(app, sid, pid)
    rows.new_result(app, aid, sid, "ok")
    rows.new_response(app, aid, sid)
    rows.advance(app, sid, "closing")
    rows.advance(app, sid, "draining")
    rows.advance(app, sid, "sealed")
    counts = app.execute(
        "SELECT attempts, results, responses, no_result_at_seal FROM session_capture_counts WHERE session_id = %s",
        (sid,),
    ).fetchone()
    assert counts == (1, 1, 1, 0)


def test_the_guards_still_bind_the_application_role(app, owner):
    pid = rows.new_provider(owner)
    sid = rows.new_session(app, "draining")
    with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
        rows.new_attempt(app, sid, pid)


# --- migration mechanics --------------------------------------------------------------------------------


def test_round_trip_twice_leaves_the_role_but_not_its_grants(database_at):
    url = database_at("0004_integrity_guards")
    for _ in range(2):
        run_alembic(url, "upgrade", REV)
        with connect(url, autocommit=True) as c:
            assert (
                c.execute(
                    "SELECT count(*) FROM information_schema.role_table_grants WHERE grantee = %s",
                    (APP_ROLE,),
                ).fetchone()[0]
                > 0
            )
        run_alembic(url, "downgrade", "0004_integrity_guards")
        with connect(url, autocommit=True) as c:
            assert (
                c.execute(
                    "SELECT count(*) FROM information_schema.role_table_grants WHERE grantee = %s",
                    (APP_ROLE,),
                ).fetchone()[0]
                == 0
            )


def test_a_stray_grant_is_caught_by_the_assertion(database_at):
    """Mutation: give the role TRUNCATE and watch the check fail, then take it back."""
    url = database_at(REV)
    with connect(url, autocommit=True) as c:
        c.execute(f"SET ROLE {APP_ROLE}")
        assert privilege_violations(c) == []
        c.execute("RESET ROLE")
        c.execute(f"GRANT TRUNCATE ON poll_responses TO {APP_ROLE}")
        c.execute(f"SET ROLE {APP_ROLE}")
        assert privilege_violations(c) == [f"role {APP_ROLE} holds TRUNCATE on poll_responses"]
        c.execute("RESET ROLE")
        c.execute(f"REVOKE TRUNCATE ON poll_responses FROM {APP_ROLE}")
        c.execute(f"SET ROLE {APP_ROLE}")
        assert privilege_violations(c) == []


# --- startup ---------------------------------------------------------------------------------------------------


@pytest.fixture
def login_url(url, server_url):
    """A real login that inherits the application role, so the check runs on a live connection."""
    name = f"edgewise_test_login_{uuid.uuid4().hex[:8]}"
    with connect(server_url.replace("/postgres", "/postgres"), autocommit=True) as admin:
        admin.execute(f"CREATE ROLE {name} LOGIN PASSWORD 'pw' IN ROLE {APP_ROLE}")
    parts = urlparse(url)
    login = urlunparse(parts._replace(netloc=f"{name}:pw@{parts.hostname}:{parts.port}"))
    try:
        yield login
    finally:
        with connect(url, autocommit=True) as admin:
            admin.execute(f"DROP OWNED BY {name}")
        with connect(server_url, autocommit=True) as admin:
            admin.execute(f"DROP ROLE {name}")


def _settings(url: str, environment: str) -> Settings:
    return Settings(
        _env_file=None,
        environment=environment,
        database_url=url,
        redis_url="redis://127.0.0.1:6379/0",
    )


def test_startup_accepts_a_correctly_separated_login(login_url):
    assert_at_startup(_settings(login_url, "production"))


def test_startup_refuses_the_owning_role_outside_development(url):
    with pytest.raises(PrivilegeSeparationError, match="superuser"):
        assert_at_startup(_settings(url, "production"))


def test_startup_does_not_check_in_development(url):
    assert_at_startup(_settings(url, "development"))  # development connects as the owner
