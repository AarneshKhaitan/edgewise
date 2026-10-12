"""Record a valid but empty order book as its own response-level exclusion.

Revision ID: 0013_empty_order_book_exclusion
Revises: 0012_http_response_evidence

An order book with no resting levels is well-formed provider data with no quote. Recording it as
``malformed_payload`` would conflate a liquidity fact with a parser or provider-format defect.
"""

from alembic import op

revision = "0013_empty_order_book_exclusion"
down_revision = "0012_http_response_evidence"
branch_labels = None
depends_on = None

_CONSTRAINT = "response_derivations_exclusion_reason_check"
_DROP_UNNAMED_REASON_CHECK = """
DO $$
DECLARE
  target text;
BEGIN
  SELECT conname INTO STRICT target
  FROM pg_constraint
  WHERE conrelid = 'response_derivations'::regclass
    AND contype = 'c'
    AND pg_get_constraintdef(oid) LIKE '%no_markets_in_payload%';
  EXECUTE format('ALTER TABLE response_derivations DROP CONSTRAINT %I', target);
END
$$
"""


def upgrade() -> None:
    op.execute(_DROP_UNNAMED_REASON_CHECK)
    op.execute(
        f"ALTER TABLE response_derivations ADD CONSTRAINT {_CONSTRAINT} CHECK ("
        "exclusion_reason IS NULL OR exclusion_reason IN "
        "('malformed_payload','no_markets_in_payload','empty_order_book'))"
    )


def downgrade() -> None:
    # Refuses (constraint violation) if empty_order_book rows exist rather than rewriting history.
    op.execute(f"ALTER TABLE response_derivations DROP CONSTRAINT {_CONSTRAINT}")
    op.execute(
        f"ALTER TABLE response_derivations ADD CONSTRAINT {_CONSTRAINT} CHECK ("
        "exclusion_reason IS NULL OR exclusion_reason IN "
        "('malformed_payload','no_markets_in_payload'))"
    )
