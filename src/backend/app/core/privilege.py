"""Assert privilege separation on the live connection.

Migration 0005 gives the application role exactly the rights in
app.models.integrity.APP_PRIVILEGES. This module checks that the connection the application is
actually using holds no more: a deployment that points the application at the owning role, at a
superuser, or at a role someone granted TRUNCATE to, silently removes the last line of defence
(TRUNCATE fires no trigger, and an owner can disable one). It runs at startup outside
development and fails closed.

It checks the connection's EFFECTIVE rights (has_table_privilege), so inherited and
membership-based rights are counted, not just direct grants.
"""

from __future__ import annotations

import psycopg

from app.core.config import Settings
from app.models.integrity import APP_PRIVILEGES, TABLE_PRIVILEGES


class PrivilegeSeparationError(RuntimeError):
    """Raised at startup when the connection holds more than the application should."""


def _application_tables(conn: psycopg.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version'"
    ).fetchall()
    return sorted(r[0] for r in rows)


def privilege_violations(conn: psycopg.Connection) -> list[str]:
    """Every way the current role holds more (or less) than APP_PRIVILEGES. Empty means separated."""
    violations: list[str] = []
    role = conn.execute("SELECT current_user").fetchone()[0]

    flags = conn.execute(
        "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles WHERE rolname = current_user"
    ).fetchone()
    for name, held in zip(("superuser", "createrole", "createdb", "bypassrls"), flags, strict=True):
        if held:
            violations.append(f"role {role} has {name}")

    if conn.execute("SELECT has_schema_privilege(current_user, 'public', 'CREATE')").fetchone()[0]:
        violations.append(f"role {role} can CREATE in schema public")

    for table in _application_tables(conn):
        owner = conn.execute(
            "SELECT tableowner FROM pg_tables WHERE schemaname = 'public' AND tablename = %s",
            (table,),
        ).fetchone()[0]
        if conn.execute("SELECT pg_has_role(current_user, %s, 'MEMBER')", (owner,)).fetchone()[0]:
            violations.append(f"role {role} is, or is a member of, the owner of {table}")
        allowed = APP_PRIVILEGES.get(table)
        if allowed is None:
            violations.append(
                f"{table} has no entry in APP_PRIVILEGES (declare what the app may do)"
            )
            allowed = frozenset()
        for privilege in TABLE_PRIVILEGES:
            held = conn.execute(
                "SELECT has_table_privilege(current_user, %s, %s)", (f"public.{table}", privilege)
            ).fetchone()[0]
            if held and privilege not in allowed:
                violations.append(f"role {role} holds {privilege} on {table}")
            if not held and privilege in allowed:
                violations.append(f"role {role} lacks {privilege} on {table}, which it needs")
    return violations


def assert_privilege_separation(conn: psycopg.Connection) -> None:
    violations = privilege_violations(conn)
    if violations:
        raise PrivilegeSeparationError(
            "privilege separation does not hold for this connection:\n  - "
            + "\n  - ".join(violations)
        )


def assert_at_startup(settings: Settings) -> None:
    """Called when the application starts. Development is exempt: it connects as the owner."""
    if settings.environment == "development":
        return
    if not settings.database_url:
        raise PrivilegeSeparationError("no database configured")
    with psycopg.connect(settings.database_url, connect_timeout=5) as conn:
        assert_privilege_separation(conn)
