"""Operator configuration of the budget ledgers and the price book (record §4.4, B20, D5).

These are operator tasks: neither application role may write `budget_ledger` or `llm_prices`, so
these functions only succeed on the owning role's connection. Nothing here runs by default, and
recording a real Groq price is a D5 step with its `source` — the placeholders in the record's
arithmetic are not prices.
"""

from __future__ import annotations

from decimal import Decimal

import psycopg

SYSTEM_BUDGET_REF = "system"
SYSTEM_ACCOUNT_BUDGET_REF = "account:system"


def configure_budgets(conn: psycopg.Connection, *, cap_cents: int, daily_calls: int) -> None:
    """The one system ledger and the system analyst's account ledger, created if absent."""
    with conn.transaction():
        conn.execute(
            "INSERT INTO budget_ledger (budget_ref, scope, cap_cents, daily_calls_cap, updated_at) "
            "VALUES (%s, 'system', %s, %s, now()) ON CONFLICT (budget_ref) DO NOTHING",
            (SYSTEM_BUDGET_REF, cap_cents, daily_calls),
        )
        conn.execute(
            "INSERT INTO budget_ledger (budget_ref, scope, account_id, cap_cents, daily_calls_cap, "
            "updated_at) SELECT %s, 'account', id, %s, %s, now() FROM analysts "
            "WHERE analyst_kind = 'system' ON CONFLICT (budget_ref) DO NOTHING",
            (SYSTEM_ACCOUNT_BUDGET_REF, cap_cents, daily_calls),
        )


def record_price(
    conn: psycopg.Connection,
    *,
    price_ref: str,
    provider: str,
    model_id: str,
    input_cents_per_mtok: Decimal,
    output_cents_per_mtok: Decimal,
    source: str,
) -> None:
    """Append a price row. A change of price is a new price_ref, never an edit (path 128)."""
    conn.execute(
        "INSERT INTO llm_prices (price_ref, provider, model_id, input_cents_per_mtok, "
        "output_cents_per_mtok, recorded_at, source) VALUES (%s, %s, %s, %s, %s, now(), %s)",
        (price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok, source),
    )
