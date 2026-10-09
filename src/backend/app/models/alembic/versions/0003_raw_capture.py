"""providers and the three append-only raw-capture relations (shape only).

Revision ID: 0003_raw_capture
Revises: 0002_collection_sessions

The DDL is the one in docs/testing/WAVE-01-ACCEPTANCE.md 3.2, which was executed against
PostgreSQL 16 and each case exercised. Three relations, no UPDATE anywhere in the raw layer:

  poll_attempts          the initiation fact, immutable the instant it exists
  poll_attempt_results   the terminal outcome, zero or one per attempt (absence = unresolved)
  poll_responses         the body, only for a result whose outcome is 'ok'

"Only for an ok result" is enforced by a KEY, not a CHECK: a CHECK sees only its own table
and cannot see the other row's outcome. poll_attempt_results.is_ok is a stored generated
column, and poll_responses references (attempt_id, session_id, is_ok) with is_ok pinned true.

providers is created EMPTY. Seeding is change-controlled and arrives separately (0006),
because provider identity is what B1 and the G1 spike decide.

Enforcement that needs the previous row, another table or a lock (append-only triggers, the
session-state locks, the sealing precondition) is 0004_integrity_guards.
"""

from alembic import op

revision = "0003_raw_capture"
down_revision = "0002_collection_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE providers (
          id           bigserial PRIMARY KEY,
          slug         text NOT NULL UNIQUE,
          display_name text NOT NULL,
          domain       text NOT NULL,
          created_at   timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE poll_attempts (
          id             bigserial PRIMARY KEY,
          session_id     bigint NOT NULL REFERENCES collection_sessions(id) ON DELETE RESTRICT,
          provider_id    bigint NOT NULL REFERENCES providers(id) ON DELETE RESTRICT,
          requested_at   timestamptz NOT NULL,
          request_digest bytea NOT NULL CHECK (octet_length(request_digest) = 32),
          UNIQUE (id, session_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE poll_attempt_results (
          attempt_id   bigint PRIMARY KEY REFERENCES poll_attempts(id) ON DELETE RESTRICT,
          session_id   bigint NOT NULL,
          outcome      text NOT NULL CHECK (outcome IN ('ok','timeout','http_error','rate_limited')),
          completed_at timestamptz NOT NULL,
          http_status  int,
          error_class  text,
          -- Stored and generated, so a response can reference the OUTCOME, not merely the row.
          is_ok        boolean GENERATED ALWAYS AS (outcome = 'ok') STORED,
          UNIQUE (attempt_id, session_id),
          UNIQUE (attempt_id, session_id, is_ok),
          FOREIGN KEY (attempt_id, session_id)
            REFERENCES poll_attempts (id, session_id) ON DELETE RESTRICT,
          -- Status and outcome agree, exhaustively over the enum. The earlier pair of checks
          -- only required "null exactly when timeout" and a 100..599 range, which permitted
          -- ok + 500, rate_limited + 200 and http_error + 200 -- three contradictions in a
          -- column whose purpose is to say what happened. CASE over outcome cannot omit a
          -- branch without returning NULL, which a CHECK treats as satisfied, so the enum
          -- constraint above and this one are what make it total.
          -- coalesce(..., false) is what makes this total. A CHECK treats NULL as satisfied,
          -- and NULL arises two ways here: an outcome with no CASE branch, and a branch whose
          -- comparison takes a NULL status -- `NULL BETWEEN 200 AND 299` is NULL, not false,
          -- so without the coalesce a missing status passed on every non-timeout outcome.
          CHECK (coalesce(
            CASE outcome
              WHEN 'timeout'      THEN http_status IS NULL
              WHEN 'ok'           THEN http_status BETWEEN 200 AND 299
              WHEN 'rate_limited' THEN http_status = 429
              WHEN 'http_error'   THEN http_status BETWEEN 400 AND 599 AND http_status <> 429
            END, false)),
          -- A failure says why; a success has nothing to explain.
          CHECK ((outcome = 'ok') = (error_class IS NULL))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE poll_responses (
          id               bigserial PRIMARY KEY,
          attempt_id       bigint NOT NULL UNIQUE,
          session_id       bigint NOT NULL,
          is_ok            boolean NOT NULL CHECK (is_ok),
          received_at      timestamptz NOT NULL,
          body_sha256      bytea NOT NULL CHECK (octet_length(body_sha256) = 32),
          payload_ref      text  NOT NULL CHECK (payload_ref ~ '^sha256:[0-9a-f]{64}$'),
          content_encoding text,
          UNIQUE (id, session_id),
          -- One key, three guarantees: the result exists, it belongs to the same session, and
          -- its outcome is 'ok'. The layer is append-only, so a result can never leave 'ok'.
          FOREIGN KEY (attempt_id, session_id, is_ok)
            REFERENCES poll_attempt_results (attempt_id, session_id, is_ok) ON DELETE RESTRICT,
          -- The reference and the digest cannot disagree: one is derived from the other.
          CHECK (payload_ref = 'sha256:' || encode(body_sha256, 'hex'))
        )
        """
    )
    # MON-01 denominators. no_result_at_seal is attempts that never got a result, reported only
    # once the session is sealed and distinct from a provider failure (Record 3.2).
    op.execute(
        """
        CREATE VIEW session_capture_counts AS
        SELECT s.id AS session_id,
          (SELECT count(*) FROM poll_attempts a WHERE a.session_id = s.id) AS attempts,
          (SELECT count(*) FROM poll_attempt_results r WHERE r.session_id = s.id) AS results,
          (SELECT count(*) FROM poll_responses p WHERE p.session_id = s.id) AS responses,
          (SELECT count(*) FROM poll_attempt_results r
             WHERE r.session_id = s.id AND NOT r.is_ok) AS failed_results,
          CASE WHEN s.state = 'sealed' THEN
            (SELECT count(*) FROM poll_attempts a
               WHERE a.session_id = s.id
                 AND NOT EXISTS (SELECT 1 FROM poll_attempt_results r WHERE r.attempt_id = a.id))
          END AS no_result_at_seal
        FROM collection_sessions s
        """
    )


def downgrade() -> None:
    op.execute("DROP VIEW session_capture_counts")
    op.execute("DROP TABLE poll_responses")
    op.execute("DROP TABLE poll_attempt_results")
    op.execute("DROP TABLE poll_attempts")
    op.execute("DROP TABLE providers")
