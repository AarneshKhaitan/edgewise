"""Wave 4 MR-D: `local_call_cap`, a deferral that never reached the provider.

Revision ID: 0019_local_call_cap
Revises: 0018_evaluation_layer

When the explanation worker's process-level call cap (EDGEWISE_EXPLAIN_MAX_CALLS) is spent, the
next attempt is stopped BEFORE begin_attempt: no reservation, no settlement, no provider usage and
no ledger charge. The job is deferred with this reason so the stop is visible and honest
(WAVE-04-ACCEPTANCE revision 2.13, row 8). An attempt actually handed to the provider keeps its
conservative accounting. Only the listed-reasons CHECK widens; downgrade refuses while any job
carries the new reason.
"""

from alembic import op

revision = "0019_local_call_cap"
down_revision = "0018_evaluation_layer"
branch_labels = None
depends_on = None

BEFORE = "('budget_exhausted','daily_call_limit','concurrency_limit','provider_unavailable')"
AFTER = (
    "('budget_exhausted','daily_call_limit','concurrency_limit','provider_unavailable',"
    "'local_call_cap')"
)


def _listed(values: str) -> str:
    return (
        "ALTER TABLE explanation_jobs ADD CONSTRAINT explanation_jobs_defer_reason_listed "
        f"CHECK (defer_reason IS NULL OR defer_reason IN {values})"
    )


def upgrade() -> None:
    op.execute("ALTER TABLE explanation_jobs DROP CONSTRAINT explanation_jobs_defer_reason_listed")
    op.execute(_listed(AFTER))


def downgrade() -> None:
    op.execute("ALTER TABLE explanation_jobs DROP CONSTRAINT explanation_jobs_defer_reason_listed")
    op.execute(_listed(BEFORE))  # fails, as it should, while a job is deferred local_call_cap
