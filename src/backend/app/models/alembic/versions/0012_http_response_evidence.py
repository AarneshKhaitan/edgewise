"""Retain safe HTTP response metadata and bodies for every completed HTTP attempt.

Revision ID: 0012_http_response_evidence
Revises: 0011_wave2_integrity_followups
"""

from alembic import op

revision = "0012_http_response_evidence"
down_revision = "0011_wave2_integrity_followups"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE poll_attempt_results ADD COLUMN response_headers jsonb NOT NULL DEFAULT '{}'::jsonb"
    )
    op.execute("ALTER TABLE poll_attempt_results ADD COLUMN response_sha256 bytea")
    op.execute("ALTER TABLE poll_attempt_results ADD COLUMN response_payload_ref text")
    op.execute("ALTER TABLE poll_attempt_results ADD COLUMN response_content_encoding text")
    op.execute("""
      ALTER TABLE poll_attempt_results ADD CONSTRAINT poll_attempt_response_evidence_shape CHECK (
        jsonb_typeof(response_headers) = 'object'
        AND ((response_payload_ref IS NULL AND response_sha256 IS NULL)
          OR (response_payload_ref ~ '^sha256:[0-9a-f]{64}$'
            AND octet_length(response_sha256) = 32
            AND response_payload_ref = 'sha256:' || encode(response_sha256, 'hex')))
        AND (outcome <> 'timeout' OR response_payload_ref IS NULL)
      )
    """)


def downgrade() -> None:
    op.execute(
        "ALTER TABLE poll_attempt_results DROP CONSTRAINT poll_attempt_response_evidence_shape"
    )
    op.execute("ALTER TABLE poll_attempt_results DROP COLUMN response_content_encoding")
    op.execute("ALTER TABLE poll_attempt_results DROP COLUMN response_payload_ref")
    op.execute("ALTER TABLE poll_attempt_results DROP COLUMN response_sha256")
    op.execute("ALTER TABLE poll_attempt_results DROP COLUMN response_headers")
