"""Wave 4 dashboard: `discrepancies.observed_at`, the market time beside the decision time.

Revision ID: 0020_discrepancy_observed_at
Revises: 0019_local_call_cap

`detected_at` truthfully records when EDGEWISE made the detector decision -- for a batch scope,
the processing time, which can be minutes after the market moved. `observed_at` is the triggering
market snapshot's `received_ts`: when the observation that qualified reached EDGEWISE. The UI's
"market observed" time and quote ages use it; `detected_at` keeps its audit, processing and
evidence-cutoff meaning (WAVE-04-ACCEPTANCE revision 2.14). Existing rows are backfilled from their
own detector input's snapshot -- the only time the immutability trigger is set aside -- and the
column is then NOT NULL and, like the rest of the row, immutable. A market cannot be observed after
the decision it triggered.
"""

from alembic import op

revision = "0020_discrepancy_observed_at"
down_revision = "0019_local_call_cap"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE discrepancies ADD COLUMN observed_at timestamptz")
    op.execute("ALTER TABLE discrepancies DISABLE TRIGGER discrepancies_immutable")
    op.execute(
        "UPDATE discrepancies d SET observed_at = ms.received_ts FROM detector_inputs di "
        "JOIN market_snapshots ms ON ms.id = di.market_snapshot_id "
        "WHERE di.scope_id = d.scope_id AND di.seq = d.seq"
    )
    op.execute("ALTER TABLE discrepancies ENABLE TRIGGER discrepancies_immutable")
    op.execute("ALTER TABLE discrepancies ALTER COLUMN observed_at SET NOT NULL")
    op.execute(
        "ALTER TABLE discrepancies ADD CONSTRAINT discrepancies_observed_before_detected "
        "CHECK (observed_at <= detected_at)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE discrepancies DROP CONSTRAINT discrepancies_observed_before_detected")
    op.execute("ALTER TABLE discrepancies DROP COLUMN observed_at")
