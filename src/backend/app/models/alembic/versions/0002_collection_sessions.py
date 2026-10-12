"""collection_sessions: the session storage primitive (shape only).

Revision ID: 0002_collection_sessions
Revises: 0001_baseline

A storage primitive, not an operating schedule: it records that a session exists and what
state it is in; nothing opens one on a cadence (B11 is not baselined). This revision is the
shape -- columns and the CHECKs that can see one row. Transitions, terminal immutability
and the sealing precondition need the previous row and other tables, so they arrive in
0004_integrity_guards.

Per-state field presence is enforced here as CHECKs (Record 3.4): they hold for every
writer, including one that bypasses the transition trigger by being the table owner.
"""

from alembic import op

revision = "0002_collection_sessions"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE collection_sessions (
          id             bigserial PRIMARY KEY,
          state          text NOT NULL
                           CHECK (state IN ('planned','active','closing','draining','sealed','failed')),
          drain_outcome  text CHECK (drain_outcome IN ('complete','incomplete')),
          -- Stored and generated: the target of the Wave 4 composite foreign key that makes
          -- un-sealing a referenced session (path 1) impossible. Adding it later would mean
          -- migrating a populated table.
          is_sealed      boolean GENERATED ALWAYS AS (state = 'sealed') STORED,
          planned_start  timestamptz NOT NULL,
          planned_end    timestamptz NOT NULL,
          opened_at      timestamptz,
          closed_at      timestamptz,
          sealed_at      timestamptz,
          failure_reason text,
          created_at     timestamptz NOT NULL DEFAULT now(),
          UNIQUE (id, is_sealed),
          CHECK (planned_end > planned_start),
          CHECK ((state = 'sealed') = (drain_outcome IS NOT NULL)),
          CHECK ((state = 'failed') = (failure_reason IS NOT NULL)),
          CHECK (failure_reason IS NULL OR btrim(failure_reason) <> ''),
          -- Required and forbidden fields per state (Record 3.4).
          CONSTRAINT planned_fields  CHECK (state <> 'planned'
            OR (opened_at IS NULL AND closed_at IS NULL AND sealed_at IS NULL)),
          CONSTRAINT active_fields   CHECK (state <> 'active'
            OR (opened_at IS NOT NULL AND closed_at IS NULL AND sealed_at IS NULL)),
          CONSTRAINT closing_fields  CHECK (state <> 'closing'
            OR (opened_at IS NOT NULL AND closed_at IS NOT NULL AND sealed_at IS NULL)),
          CONSTRAINT draining_fields CHECK (state <> 'draining'
            OR (opened_at IS NOT NULL AND closed_at IS NOT NULL AND sealed_at IS NULL)),
          CONSTRAINT sealed_fields   CHECK (state <> 'sealed'
            OR (opened_at IS NOT NULL AND closed_at IS NOT NULL AND sealed_at IS NOT NULL)),
          -- failed is reachable from active, closing and draining, so closed_at may or may not
          -- be set; it can never carry sealed_at (a failed session is never sealed).
          CONSTRAINT failed_fields   CHECK (state <> 'failed'
            OR (opened_at IS NOT NULL AND sealed_at IS NULL))
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE collection_sessions")
