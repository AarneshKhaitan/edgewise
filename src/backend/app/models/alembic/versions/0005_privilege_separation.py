"""privilege separation: the application role gets what it needs and nothing else.

Revision ID: 0005_privilege_separation
Revises: 0004_integrity_guards

TRUNCATE fires no row trigger, and a trigger cannot stop a role that owns the table from
disabling it. So the last line of defence is not a trigger but the absence of a right
(Build Plan section 11). The application role:

  * has no TRUNCATE, no DELETE, no REFERENCES and no TRIGGER on anything;
  * is not the owner of anything, so it can neither DROP a table nor disable a trigger;
  * can only SELECT providers (configuration, not application data);
  * can SELECT/INSERT the three raw-capture relations and SELECT/INSERT/UPDATE sessions,
    the UPDATE being the state machine (the transition trigger decides which are permitted).

Migrations run as the owning role. The role is created NOLOGIN: logging in as it is a
deployment decision (ALTER ROLE ... LOGIN PASSWORD), never a value in the repository.

The grants must equal app.models.integrity.APP_PRIVILEGES; a test asserts it, and
core/privilege.py checks the live connection at startup outside development.

Downgrade revokes but does not DROP the role: roles are cluster-wide, so dropping it here
would break every other database on the server that uses it.
"""

from alembic import op

revision = "0005_privilege_separation"
down_revision = "0004_integrity_guards"
branch_labels = None
depends_on = None

ROLE = "edgewise_app"
SEQUENCES = ("collection_sessions_id_seq", "poll_attempts_id_seq", "poll_responses_id_seq")
TABLES = (
    "collection_sessions",
    "poll_attempts",
    "poll_attempt_results",
    "poll_responses",
    "providers",
)
VIEWS = ("session_capture_counts",)


def upgrade() -> None:
    op.execute(
        f"""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
            CREATE ROLE {ROLE} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
          END IF;
        END $$
        """
    )
    # Defensive: PostgreSQL 15 and later already withhold CREATE on public from PUBLIC.
    op.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    op.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE}")
    for obj in (*TABLES, *VIEWS):
        op.execute(f"REVOKE ALL ON {obj} FROM {ROLE}")  # start from nothing, grant explicitly
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON collection_sessions TO {ROLE}")
    op.execute(
        f"GRANT SELECT, INSERT ON poll_attempts, poll_attempt_results, poll_responses TO {ROLE}"
    )
    op.execute(f"GRANT SELECT ON providers TO {ROLE}")
    op.execute(f"GRANT SELECT ON session_capture_counts TO {ROLE}")
    for seq in SEQUENCES:
        op.execute(f"GRANT USAGE, SELECT ON SEQUENCE {seq} TO {ROLE}")


def downgrade() -> None:
    for seq in SEQUENCES:
        op.execute(f"REVOKE ALL ON SEQUENCE {seq} FROM {ROLE}")
    for obj in (*TABLES, *VIEWS):
        op.execute(f"REVOKE ALL ON {obj} FROM {ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {ROLE}")
