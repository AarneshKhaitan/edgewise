"""Provision the development-only `dev:` analysts (revision 2.12, decision 3; criterion C-23).

    python -m app.evaluation.dev_analysts --database-url <owner url>

The disabled-auth development principals (app/api/auth.py DEV_IDENTITIES) resolve to
`analysts.clerk_user_id`. Before Clerk (MR-E) no human analyst exists, so this command creates one
immutable human row per development principal — including the privileged demo identity — and
each one's account ledger, so a replay run has an owner to charge (RES-01).

It refuses outside EDGEWISE_ENVIRONMENT=development. It never touches AUTH_MODE=required, never
writes a Clerk identifier (every id is `dev:`-prefixed, which no Clerk id can be), and never
updates an existing row: analysts are immutable, and Clerk users are separate rows in MR-E. The
ledgers start with a zero cap, so no development identity can spend until someone decides it may.
"""

from __future__ import annotations

import argparse
import sys

import psycopg

from app.api.auth import DEV_IDENTITIES
from app.core.config import load_settings
from app.evaluation.runner import account_budget_ref


def provision(conn: psycopg.Connection) -> dict[str, int]:
    """Idempotent: an existing `dev:` analyst is reused, never modified."""
    ids = {}
    with conn.transaction():
        for name, principal in DEV_IDENTITIES.items():
            if not principal.provisioned or principal.user_id is None:
                continue  # `pending` has no analyst, by definition
            assert principal.user_id.startswith("dev:"), principal.user_id
            conn.execute(
                "INSERT INTO analysts (analyst_kind, clerk_user_id, state, is_privileged, "
                "created_at, activated_at) VALUES ('human', %s, 'active', %s, now(), now()) "
                "ON CONFLICT (clerk_user_id) DO NOTHING",
                (principal.user_id, principal.privileged),
            )
            analyst, privileged = conn.execute(
                "SELECT id, is_privileged FROM analysts WHERE clerk_user_id = %s",
                (principal.user_id,),
            ).fetchone()
            if privileged != principal.privileged:
                raise RuntimeError(f"{principal.user_id} exists with a different privilege")
            conn.execute(
                "INSERT INTO budget_ledger (budget_ref, scope, account_id, cap_cents, "
                "daily_calls_cap, updated_at) VALUES (%s, 'account', %s, 0, 0, now()) "
                "ON CONFLICT (budget_ref) DO NOTHING",
                (account_budget_ref(analyst), analyst),
            )
            ids[name] = analyst
    return ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", required=True)
    args = parser.parse_args(argv)
    if load_settings().environment != "development":
        print("refused: dev analysts exist only in development", file=sys.stderr)
        return 2
    with psycopg.connect(args.database_url, autocommit=True) as conn:
        for name, analyst in provision(conn).items():
            print(f"{name}: analyst {analyst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
