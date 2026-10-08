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


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    for item in items:
        for mark in item.iter_markers("req"):
            for rid in mark.args:
                _collected[rid] = _collected.get(rid, 0) + 1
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


def _declared() -> list[str]:
    return [
        ln.strip()
        for ln in REQUIREMENTS_FILE.read_text().splitlines()
        if ln.strip() and not ln.startswith("#")
    ]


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


def pytest_sessionfinish(session, exitstatus):
    collected = _collected
    declared = _declared()
    lines = [
        "# Traceability matrix (generated)",
        "",
        "| Requirement | Tests | Passed | Skipped | Failed |",
        "| --- | --- | --- | --- | --- |",
    ]
    missing = []
    for rid in declared:
        r = _results.get(rid, {"passed": 0, "failed": 0, "skipped": 0})
        lines.append(
            f"| {rid} | {collected.get(rid, 0)} | {r['passed']} | {r['skipped']} | {r['failed']} |"
        )
        if not collected.get(rid):
            missing.append(rid)
    out = Path(__file__).resolve().parents[1] / "build" / "traceability.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    if missing and not session.config.getoption("collectonly", False):
        print(f"\nTRACEABILITY FAILURE: no test for committed requirement(s): {', '.join(missing)}")
        session.exitstatus = 1
