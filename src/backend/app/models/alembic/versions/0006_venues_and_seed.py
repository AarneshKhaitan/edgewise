"""Venue identity and per-venue raw-capture provenance.

Revision ID: 0006_venues_and_seed
Revises: 0005_privilege_separation

The schema is ready for controlled provider/venue seeding, but remains empty while B1/B13 are
pending. Existing raw rows have no defensible venue backfill, so this revision refuses to run
against a database that has captured anything.
"""

from alembic import op

revision = "0006_venues_and_seed"
down_revision = "0005_privilege_separation"
branch_labels = None
depends_on = None

ROLE = "edgewise_app"


def upgrade() -> None:
    op.execute(
        """
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM poll_attempts) OR EXISTS (SELECT 1 FROM poll_responses) THEN
            RAISE EXCEPTION '0006 requires empty raw-capture tables; no venue backfill is defensible'
              USING ERRCODE = '55000';
          END IF;
        END $$
        """
    )
    op.execute(
        """
        CREATE TABLE venues (
          id             bigserial PRIMARY KEY,
          provider_id    bigint NOT NULL REFERENCES providers(id) ON DELETE RESTRICT,
          slug           text NOT NULL UNIQUE
                           CHECK (slug ~ '^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$'),
          display_name   text NOT NULL,
          failure_domain text NOT NULL,
          b1_reference   text NOT NULL,
          created_at     timestamptz NOT NULL,
          UNIQUE (id, provider_id)
        )
        """
    )
    op.execute(
        """
        ALTER TABLE poll_attempts
          ADD COLUMN venue_id bigint NOT NULL,
          ADD CONSTRAINT fk_poll_attempts_venue
            FOREIGN KEY (venue_id) REFERENCES venues (id) ON DELETE RESTRICT,
          ADD CONSTRAINT fk_poll_attempts_venue_provider
            FOREIGN KEY (venue_id, provider_id) REFERENCES venues (id, provider_id)
            ON DELETE RESTRICT,
          ADD CONSTRAINT uq_poll_attempts_id_venue UNIQUE (id, venue_id)
        """
    )
    op.execute(
        """
        ALTER TABLE poll_responses
          ADD COLUMN venue_id bigint NOT NULL,
          ADD CONSTRAINT fk_poll_responses_attempt_venue
            FOREIGN KEY (attempt_id, venue_id) REFERENCES poll_attempts (id, venue_id)
            ON DELETE RESTRICT,
          ADD CONSTRAINT uq_poll_responses_id_venue UNIQUE (id, venue_id)
        """
    )
    op.execute(
        """
        CREATE VIEW venue_capture_counts AS
        SELECT s.id AS session_id, s.state, v.id AS venue_id, v.provider_id,
          capture.attempts, capture.results, capture.responses, capture.failed_results,
          CASE WHEN s.state = 'sealed' THEN capture.no_result_at_seal END AS no_result_at_seal,
          capture.failed_results +
            CASE WHEN s.state = 'sealed' THEN capture.no_result_at_seal ELSE 0 END AS failures,
          (capture.failed_results +
            CASE WHEN s.state = 'sealed' THEN capture.no_result_at_seal ELSE 0 END)::numeric
            / NULLIF(capture.attempts, 0) AS attempt_failure_rate,
          (capture.last_requested_at - capture.first_requested_at)
            / NULLIF((capture.attempts - 1)::double precision, 0) AS mean_attempt_interval
        FROM collection_sessions s
        CROSS JOIN venues v
        CROSS JOIN LATERAL (
          SELECT count(DISTINCT a.id) AS attempts,
            count(DISTINCT r.attempt_id) AS results,
            count(DISTINCT p.id) AS responses,
            count(DISTINCT r.attempt_id) FILTER (WHERE NOT r.is_ok) AS failed_results,
            count(DISTINCT a.id) FILTER (WHERE r.attempt_id IS NULL) AS no_result_at_seal,
            min(a.requested_at) AS first_requested_at,
            max(a.requested_at) AS last_requested_at
          FROM poll_attempts a
          LEFT JOIN poll_attempt_results r ON r.attempt_id = a.id
          LEFT JOIN poll_responses p ON p.attempt_id = a.id
          WHERE a.session_id = s.id AND a.venue_id = v.id
        ) capture
        """
    )

    # Configuration is read-only to the app. No provider or venue is seeded until B1/B13
    # approval evidence exists; synthetic test rows are created only in disposable test DBs.
    op.execute(f"REVOKE ALL ON venues FROM {ROLE}")
    op.execute(f"GRANT SELECT ON venues TO {ROLE}")
    op.execute(f"REVOKE ALL ON venue_capture_counts FROM {ROLE}")
    op.execute(f"GRANT SELECT ON venue_capture_counts TO {ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON SEQUENCE venues_id_seq TO {ROLE}")


def downgrade() -> None:
    op.execute(
        """
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM poll_attempts) OR EXISTS (SELECT 1 FROM poll_responses) THEN
            RAISE EXCEPTION 'cannot remove venue provenance while raw captures exist'
              USING ERRCODE = '55000';
          END IF;
        END $$
        """
    )
    op.execute(f"REVOKE ALL ON venue_capture_counts FROM {ROLE}")
    op.execute("DROP VIEW venue_capture_counts")
    op.execute(f"REVOKE ALL ON SEQUENCE venues_id_seq FROM {ROLE}")
    op.execute(f"REVOKE ALL ON venues FROM {ROLE}")
    op.execute("ALTER TABLE poll_responses DROP CONSTRAINT uq_poll_responses_id_venue")
    op.execute("ALTER TABLE poll_responses DROP CONSTRAINT fk_poll_responses_attempt_venue")
    op.execute("ALTER TABLE poll_responses DROP COLUMN venue_id")
    op.execute("ALTER TABLE poll_attempts DROP CONSTRAINT uq_poll_attempts_id_venue")
    op.execute("ALTER TABLE poll_attempts DROP CONSTRAINT fk_poll_attempts_venue_provider")
    op.execute("ALTER TABLE poll_attempts DROP CONSTRAINT fk_poll_attempts_venue")
    op.execute("ALTER TABLE poll_attempts DROP COLUMN venue_id")
    op.execute("DROP TABLE venues")
