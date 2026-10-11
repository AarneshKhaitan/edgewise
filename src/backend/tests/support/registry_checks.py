"""The checkers behind the three meta-tests, as plain functions over plain data.

They are functions rather than test bodies so that they can be run twice: once over the live
schema and registry (the meta-tests proper) and once over deliberately broken copies, to prove
each checker FAILS when its class of omission is introduced (tests/meta/test_meta_tests_fail...).
A meta-test that has never been seen to fail protects nothing.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg

from app.models.integrity import (
    OPERATIONS,
    PATHS,
    Guard,
    Mechanism,
    PathSpec,
    StateRule,
)

ROOT = Path(__file__).resolve().parents[2]
TG_INSERT, TG_DELETE, TG_UPDATE = 4, 8, 16
OP_BIT = {"INSERT": TG_INSERT, "DELETE": TG_DELETE, "UPDATE": TG_UPDATE}
TG_BEFORE = 2


@dataclass(frozen=True)
class TriggerInfo:
    name: str
    before: bool
    operations: frozenset[str]
    body: str


@dataclass
class LiveSchema:
    """What the database actually contains, reduced to what the registry makes claims about."""

    tables: set[str]
    triggers: dict[str, list[TriggerInfo]] = field(default_factory=dict)
    own_constraints: dict[str, set[str]] = field(default_factory=dict)  # contype letters
    referenced_by_fk: set[str] = field(default_factory=set)


def read_schema(conn: psycopg.Connection) -> LiveSchema:
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
        ).fetchall()
    }
    schema = LiveSchema(tables=tables)
    for relname, tgname, tgtype, body in conn.execute(
        "SELECT c.relname, t.tgname, t.tgtype, p.prosrc FROM pg_trigger t "
        "JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_proc p ON p.oid = t.tgfoid "
        "WHERE NOT t.tgisinternal AND c.relnamespace = 'public'::regnamespace"
    ).fetchall():
        ops = frozenset(op for op, bit in OP_BIT.items() if tgtype & bit)
        schema.triggers.setdefault(relname, []).append(
            TriggerInfo(tgname, bool(tgtype & TG_BEFORE), ops, body)
        )
    for relname, contype in conn.execute(
        "SELECT conrelid::regclass::text, contype FROM pg_constraint "
        "WHERE connamespace = 'public'::regnamespace AND conrelid <> 0"
    ).fetchall():
        schema.own_constraints.setdefault(relname, set()).add(contype)
    schema.referenced_by_fk = {
        r[0]
        for r in conn.execute(
            "SELECT confrelid::regclass::text FROM pg_constraint WHERE contype = 'f'"
        ).fetchall()
    }
    return schema


# --- Meta-test 1: every relation is guarded, per operation ------------------------------------------------


def relation_problems(
    live: LiveSchema,
    guarded: dict[str, dict[str, tuple[Guard, ...]]],
    exempt: dict[str, str],
    privileges: dict[str, frozenset[str]],
    paths: dict[str, PathSpec] | None = None,
) -> list[str]:
    paths = PATHS if paths is None else paths
    problems: list[str] = []

    for table in sorted(live.tables):
        if table not in guarded and table not in exempt:
            problems.append(
                f"relation {table} exists but has no disposition (GUARDED) or exemption (EXEMPT)"
            )
    for table, reason in exempt.items():
        if not reason.strip():
            problems.append(f"exemption for {table} gives no reason")
    for table in sorted(set(guarded) - live.tables):
        problems.append(
            f"registry describes {table}, which does not exist: do not register future relations"
        )
    for table in sorted(set(privileges) - live.tables):
        problems.append(f"APP_PRIVILEGES describes {table}, which does not exist")

    for table, per_op in guarded.items():
        for op in OPERATIONS:
            guards = per_op.get(op, ())
            if not guards:
                problems.append(f"{table}.{op} has no disposition")
            for guard in guards:
                problems += _verify_guard(live, privileges, table, op, guard, paths)
    return problems


def _verify_guard(
    live: LiveSchema,
    privileges: dict[str, frozenset[str]],
    table: str,
    op: str,
    guard: Guard,
    paths: dict[str, PathSpec],
) -> list[str]:
    where = f"{table}.{op} [{guard.mechanism.value}]"
    problems = []
    if not guard.reason.strip():
        problems.append(f"{where} gives no reason")
    for path_id in guard.paths:
        if path_id not in paths:
            problems.append(f"{where} cites unknown path {path_id}")
    triggers = live.triggers.get(table, [])
    if guard.mechanism is Mechanism.TRIGGER:
        if not any(op in t.operations for t in triggers):
            problems.append(f"{where} claims a trigger but none fires on {op}")
    elif guard.mechanism is Mechanism.LOCK:
        if op != "INSERT":
            problems.append(f"{where}: a trigger-acquired lock guards INSERT")
        elif not any(t.before and op in t.operations and "FOR SHARE" in t.body for t in triggers):
            problems.append(f"{where} claims a lock but no BEFORE INSERT trigger takes FOR SHARE")
    elif guard.mechanism is Mechanism.CONSTRAINT:
        if op == "DELETE" and table not in live.referenced_by_fk:
            problems.append(f"{where} claims a constraint but no foreign key references {table}")
        elif op != "DELETE" and not live.own_constraints.get(table, set()) & {"c", "f", "u"}:
            problems.append(f"{where} claims a constraint but {table} has no CHECK, FK or UNIQUE")
    elif guard.mechanism is Mechanism.PRIVILEGE and op in privileges.get(table, frozenset()):
        problems.append(f"{where} claims a privilege guard but the application role holds {op}")
    return problems


# --- Meta-test 2: every state has its declared rules enforced --------------------------------------------


def parse_check_states(constraint_def: str) -> set[str]:
    """The quoted literals of a `state IN (...)`-style CHECK definition."""
    return set(re.findall(r"'([a-z_]+)'::text", constraint_def))


def state_machine_problems(
    machines: dict[tuple[str, str], dict[str, StateRule]],
    db_states: dict[tuple[str, str], set[str]],
    violators: dict[str, Any],
) -> list[str]:
    problems: list[str] = []
    for key, rules in machines.items():
        label = f"{key[0]}.{key[1]}"
        if key not in db_states:
            problems.append(f"{label}: no CHECK constraint on the state column was found")
        elif set(rules) != db_states[key]:
            problems.append(
                f"{label}: registry states {sorted(rules)} differ from the CHECK constraint "
                f"{sorted(db_states[key])}"
            )
        for state, rule in rules.items():
            if rule.gc_eligible and not rule.entry_predicate:
                problems.append(f"{label}.{state} is GC-eligible with no entry predicate declared")
            if rule.entry_predicate and rule.entry_predicate not in violators:
                problems.append(
                    f"{label}.{state} declares predicate {rule.entry_predicate!r} with no test "
                    "that violates it"
                )
            unknown = rule.origins - set(rules)
            if unknown:
                problems.append(f"{label}.{state} lists unknown origins {sorted(unknown)}")
    return problems


def driver_problems(
    machines: dict[tuple[str, str], dict[str, StateRule]], drivers: dict[tuple[str, str], Any]
) -> list[str]:
    """Every registered machine needs a driver, or its rules cannot be exercised (E-13)."""
    return [
        f"{table}.{column}: no driver registered; add a driver for this machine"
        for table, column in machines
        if (table, column) not in drivers
    ]


# --- Path coverage: rejection tests (B-1) and race tests (meta-test 3) ------------------------------------

Collected = list[tuple[str, str, str]]  # (nodeid, path id, kind)


def path_coverage_problems(paths: dict[str, PathSpec], collected: Collected) -> list[str]:
    problems: list[str] = []
    by_path: dict[str, set[str]] = {}
    for nodeid, path_id, kind in collected:
        if path_id not in paths:
            problems.append(f"{nodeid} is tagged with unregistered path {path_id}")
        if kind not in {"rejection", "race"}:
            problems.append(f"{nodeid} is tagged with unknown kind {kind!r}")
        by_path.setdefault(path_id, set()).add(kind)
    for path_id, spec in paths.items():
        kinds = by_path.get(path_id, set())
        if "rejection" not in kinds:
            problems.append(f"path {path_id} ({spec.summary}) has no collected rejection test")
        if spec.needs_race_test and "race" not in kinds:
            problems.append(
                f"path {path_id} ({spec.summary}) is lock-guarded but has no collected race test"
            )
    return problems


def race_problems(paths: dict[str, PathSpec], collected: Collected) -> list[str]:
    return [p for p in path_coverage_problems(paths, collected) if "race test" in p]


def rejection_problems(paths: dict[str, PathSpec], collected: Collected) -> list[str]:
    return [p for p in path_coverage_problems(paths, collected) if "race test" not in p]


_cache: dict[str, Collected] = {}


def collect_path_markers() -> Collected:
    """Collect the suite in a subprocess and return every @pytest.mark.path, regardless of -k/-m.

    A fresh process sees every test, so these meta-tests give the same answer when the outer run
    was filtered: a path cannot lose its race test by running a subset.
    """
    if "all" in _cache:
        return _cache["all"]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "paths.json"
        env = {**os.environ, "EDGEWISE_PATH_MARKER_OUT": str(out)}
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "--collect-only",
                "-q",
                "-p",
                "no:cacheprovider",
                "-p",
                "tests.support.path_plugin",
                "tests",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            check=True,
        )
        collected = [tuple(row) for row in json.loads(out.read_text())]
    _cache["all"] = collected
    return collected
