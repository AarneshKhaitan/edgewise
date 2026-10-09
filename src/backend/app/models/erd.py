"""Render the entity-relationship diagram from a migrated database.

The ERD in docs/design/ERD.md is GENERATED, never drawn by hand, and a test regenerates it from a
freshly migrated database and compares: a migration that changes the schema without regenerating the
diagram fails the build (wave-exit criterion C-6).

Regenerate, from src/backend, against a scratch database you have migrated to head:

    python -m app.models.erd --database-url postgresql://... > ../../docs/design/ERD.md
"""

from __future__ import annotations

import argparse
import sys

import psycopg

HEADER = """# Entity-relationship diagram

Generated from the migrated schema by `app/models/erd.py`; **do not edit by hand**. A test
(`tests/meta/test_erd_matches_schema.py`) regenerates it from a freshly migrated database and fails
if this file differs, so it always describes the schema at the latest migration.

Regenerate, from `src/backend`, against a scratch database migrated to head:

```
python -m app.models.erd --database-url postgresql://... > ../../docs/design/ERD.md
```

`PK` primary key, `FK` foreign key, `UK` unique. Generated columns are marked `generated`. Each
relationship is labelled with the referencing columns; a composite key is the mechanism that
makes a rule structural (for example `is_ok` ties a response to a *successful* result).
`alembic_version` is Alembic's own bookkeeping and is omitted.
"""


def _type(name: str) -> str:
    return (
        name.replace(" with time zone", "tz").replace(" ", "_").replace("(", "_").replace(")", "")
    )


def render(conn: psycopg.Connection) -> str:
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
            "AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version' ORDER BY table_name"
        ).fetchall()
    ]

    keyed: dict[tuple[str, str], set[str]] = {}
    for table, column, kind in conn.execute(
        "SELECT c.conrelid::regclass::text, a.attname, c.contype "
        "FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey) "
        "WHERE c.connamespace = 'public'::regnamespace AND c.contype IN ('p', 'u', 'f')"
    ).fetchall():
        keyed.setdefault((table, column), set()).add({"p": "PK", "u": "UK", "f": "FK"}[kind])

    lines = ["erDiagram"]
    for table in tables:
        lines.append(f"    {table} {{")
        for column, ctype, generated in conn.execute(
            "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attgenerated <> '' "
            "FROM pg_attribute a WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped "
            "ORDER BY a.attnum",
            (f"public.{table}",),
        ).fetchall():
            flags = sorted(keyed.get((table, column), set()), key=["PK", "FK", "UK"].index)
            note = ' "generated"' if generated else ""
            lines.append(
                f"        {_type(ctype)} {column}{(' ' + ','.join(flags)) if flags else ''}{note}"
            )
        lines.append("    }")

    for child, parent, columns in conn.execute(
        "SELECT c.conrelid::regclass::text, c.confrelid::regclass::text, "
        "(SELECT string_agg(a.attname, ', ' ORDER BY k.ord) FROM unnest(c.conkey) WITH ORDINALITY k(attnum, ord) "
        " JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum) "
        "FROM pg_constraint c WHERE c.contype = 'f' AND c.connamespace = 'public'::regnamespace "
        "ORDER BY 1, 2, 3"
    ).fetchall():
        lines.append(f'    {parent} ||--o{{ {child} : "{columns}"')

    views = [
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.views WHERE table_schema = 'public' ORDER BY 1"
        ).fetchall()
    ]
    note = (
        "\n\nViews (read models, not tables): " + ", ".join(f"`{v}`" for v in views) + "\n"
        if views
        else "\n"
    )
    return HEADER + "\n```mermaid\n" + "\n".join(lines) + "\n```" + note


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", required=True)
    args = parser.parse_args()
    with psycopg.connect(
        args.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    ) as conn:
        sys.stdout.write(render(conn))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
