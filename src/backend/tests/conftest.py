"""Autouse network guard: defence in depth, not a proof.

Patches socket.socket.connect to raise for any destination outside loopback and
the configured service hostnames. It catches the common path and fails fast; it
does not prove tests cannot reach an external service (a subprocess, a C-level
resolver or a transport that bypasses this call would evade it). The real controls
are credential-free CI and runner egress restriction.
"""

import os
import socket
from pathlib import Path
from urllib.parse import urlparse

import pytest

from tests.support.fixtures import (  # noqa: F401  (fixtures)
    _head_template,
    database_at,
    fresh_db,
    head_db,
    server_url,
)

LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def _allowed_hosts() -> set[str]:
    hosts = set(LOOPBACK)
    for var in ("EDGEWISE_DATABASE_URL", "EDGEWISE_REDIS_URL"):
        host = urlparse(os.environ.get(var, "")).hostname
        if host:
            hosts.add(host)
    return hosts


@pytest.fixture(autouse=True)
def network_guard(monkeypatch):
    real_connect = socket.socket.connect
    allowed = _allowed_hosts()

    def guarded(self, address):
        if isinstance(address, tuple) and address[0] not in allowed:
            raise RuntimeError(f"network guard: blocked connection to {address[0]}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)


LEVELS = ("foundation", "covered")


def _unknown_requirement_ids(requirement_ids, declared):
    return sorted(set(requirement_ids) - set(declared))


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    bad = []
    declared = _declared()
    unknown = set()
    for item in items:
        for mark in item.iter_markers("req"):
            level = mark.kwargs.get("level")
            if level not in LEVELS:
                bad.append(f"{item.nodeid}: req(level={level!r}); expected one of {LEVELS}")
                continue
            for rid in mark.args:
                if rid not in declared:
                    unknown.add(rid)
                    continue
                _collected[rid] = _collected.get(rid, 0) + 1
                _levels.setdefault(rid, set()).add(level)
    for rid in _unknown_requirement_ids(unknown, declared):
        bad.append(f"unknown requirement {rid!r}; add it to {REQUIREMENTS_FILE.name}")
    if bad:
        raise pytest.UsageError(
            "every @pytest.mark.req must declare level='foundation' or level='covered', so the "
            "matrix cannot report a requirement as satisfied when a test only builds toward it:\n  "
            + "\n  ".join(bad)
        )
    if os.environ.get("EDGEWISE_DATABASE_URL") and os.environ.get("EDGEWISE_REDIS_URL"):
        return
    skip = pytest.mark.skip(
        reason="requires_services: set EDGEWISE_DATABASE_URL and EDGEWISE_REDIS_URL"
    )
    for item in items:
        if "requires_services" in item.keywords:
            item.add_marker(skip)


# --- Traceability matrix (QP M11): generated from @pytest.mark.req, never maintained by hand ---
REQUIREMENTS_FILE = Path(__file__).with_name("requirements.txt")
_results: dict[str, dict[str, int]] = {}
_collected: dict[str, int] = {}  # counted before -m deselection
_levels: dict[str, set[str]] = {}  # levels observed on the markers for each id


def _declared() -> dict[str, str]:
    """Each line is `ID level`. The declared level is what the matrix is held to."""
    out: dict[str, str] = {}
    for ln in REQUIREMENTS_FILE.read_text().splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        rid, _, level = ln.partition(" ")
        level = level.strip()
        assert level in LEVELS, f"{REQUIREMENTS_FILE.name}: {rid} declares level {level!r}"
        out[rid] = level
    return out


def pytest_runtest_logreport(report):
    if report.when != "call" and not (report.when == "setup" and report.skipped):
        return
    marker_ids = getattr(report, "_req_ids", None)
    if marker_ids is None:
        return
    outcome = "passed" if report.passed else "skipped" if report.skipped else "failed"
    for rid in marker_ids:
        bucket = _results.setdefault(rid, {"passed": 0, "failed": 0, "skipped": 0})
        bucket[outcome] += 1


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    ids: list[str] = []
    for mark in item.iter_markers("req"):
        ids.extend(mark.args)
    report._req_ids = ids


def _is_filtered(session) -> bool:
    """True when the invocation restricted selection, so the matrix cannot be complete."""
    args = list(getattr(session.config, "invocation_params", None).args or ())
    if any(not a.startswith("-") for a in args):  # an explicit path or node id
        return True
    opt = session.config.option
    return bool(getattr(opt, "keyword", None) or getattr(opt, "markexpr", None))


def pytest_sessionfinish(session, exitstatus):
    if session.config.getoption("collectonly", False):
        return  # a collection-only run (the meta-tests spawn one) must not overwrite the matrix
    collected = _collected
    declared = _declared()
    partial = _is_filtered(session)
    lines = [
        "# Traceability matrix (generated)" + (" — PARTIAL RUN" if partial else ""),
        "",
        "`foundation` means the tests exercise what the requirement will later be measured on,",
        "not that the requirement is satisfied. Only `covered` claims satisfaction.",
        "",
    ]
    if partial:
        lines += [
            "**This run selected a subset of the suite, so these counts are not evidence of",
            "completeness.** Only an unfiltered run may be attached as acceptance evidence.",
            "",
        ]
    lines += [
        "| Requirement | Level | Tests | Passed | Skipped | Failed |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    missing = []
    mismatched = []
    for rid, declared_level in declared.items():
        r = _results.get(rid, {"passed": 0, "failed": 0, "skipped": 0})
        observed = _levels.get(rid, set())
        lines.append(
            f"| {rid} | {declared_level} | {collected.get(rid, 0)} | "
            f"{r['passed']} | {r['skipped']} | {r['failed']} |"
        )
        if not collected.get(rid):
            missing.append(rid)
        elif declared_level not in observed:
            mismatched.append(
                f"{rid} is declared {declared_level} but its tests claim {sorted(observed)}"
            )
    out = Path(__file__).resolve().parents[1] / "build" / "traceability.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    if session.config.getoption("collectonly", False) or partial:
        return
    if missing:
        print("\nTRACEABILITY FAILURE: no test for committed requirement(s): " + ", ".join(missing))
        session.exitstatus = 1
    if mismatched:
        print("\nTRACEABILITY FAILURE: declared level not evidenced:\n  " + "\n  ".join(mismatched))
        session.exitstatus = 1
