"""Explicit Windows/Python connectivity comparison; imports never perform network I/O."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

TARGETS = {
    "gamma-api.polymarket.com": "https://gamma-api.polymarket.com/markets?closed=false&limit=1",
    "external-api.kalshi.com": "https://external-api.kalshi.com/trade-api/v2/markets?limit=1&status=open",
    "www.example.com": "https://www.example.com/",
}
PROXY_VARIABLES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)


def _direct_probe_is_approved() -> bool:
    """Never use trust_env=False when it could bypass a discovered system proxy."""
    if any(os.environ.get(key) for key in PROXY_VARIABLES):
        return False
    if os.name != "nt":
        return True
    netsh = shutil.which("netsh.exe")
    if netsh is None:
        return False
    try:
        result = subprocess.run(
            [netsh, "winhttp", "show", "proxy"],
            capture_output=True,
            check=False,
            timeout=5,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    output = (result.stdout or "").casefold()
    if result.returncode != 0 or "direct access" not in output or "no proxy" not in output:
        return False
    reg = shutil.which("reg.exe")
    if reg is None:
        return False
    try:
        wininet = subprocess.run(
            [
                reg,
                "query",
                r"HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings",
            ],
            capture_output=True,
            check=False,
            timeout=5,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if wininet.returncode != 0:
        return False
    # The registry text is inspected only in memory: AutoConfigURL can contain a private PAC URL.
    settings = (wininet.stdout or "").casefold()
    proxy_enabled = re.search(r"^\s*proxyenable\s+reg_dword\s+0x0*[1-9a-f]", settings, re.MULTILINE)
    autodetect_enabled = re.search(
        r"^\s*autodetect\s+reg_dword\s+0x0*[1-9a-f]", settings, re.MULTILINE
    )
    pac_configured = re.search(r"^\s*autoconfigurl\s+reg_sz\s+\S+", settings, re.MULTILINE)
    return not (proxy_enabled or autodetect_enabled or pac_configured)


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _record(host: str, tool: str) -> dict[str, Any]:
    return {
        "host": host,
        "tool": tool,
        "timestamp": _timestamp(),
        "success": False,
        "http_status": None,
        "exception_class_chain": [],
        "errno": None,
        "winerror": None,
        "tls_verification": "enabled",
    }


def _exception_fields(record: dict[str, Any], error: BaseException) -> dict[str, Any]:
    chain: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in chain:
        chain.append(current)
        current = current.__cause__ or current.__context__
    record["exception_class_chain"] = [type(item).__name__ for item in chain]
    record["errno"] = next(
        (item.errno for item in chain if isinstance(getattr(item, "errno", None), int)), None
    )
    record["winerror"] = next(
        (item.winerror for item in chain if isinstance(getattr(item, "winerror", None), int)), None
    )
    return record


def _probe_curl(host: str, url: str) -> dict[str, Any]:
    record = _record(host, "curl.exe")
    executable = shutil.which("curl.exe")
    if executable is None:
        record["exception_class_chain"] = ["ExecutableUnavailable"]
        return record
    null_device = "NUL" if os.name == "nt" else os.devnull
    try:
        result = subprocess.run(
            [
                executable,
                "--silent",
                "--connect-timeout",
                "5",
                "--max-time",
                "8",
                "--output",
                null_device,
                "--write-out",
                "%{http_code}",
                url,
            ],
            capture_output=True,
            check=False,
            timeout=9,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return _exception_fields(record, exc)
    status_text = result.stdout.strip()
    if re.fullmatch(r"[1-5][0-9]{2}", status_text):
        record["http_status"] = int(status_text)
    record["success"] = result.returncode == 0 and record["http_status"] is not None
    if result.returncode != 0:
        record["exception_class_chain"] = [f"CurlExitCode{result.returncode}"]
    return record


def _probe_test_net(host: str) -> dict[str, Any]:
    record = _record(host, "Test-NetConnection")
    if os.name != "nt":
        record["exception_class_chain"] = ["WindowsOnlyDiagnostic"]
        return record
    executable = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
    if executable is None:
        record["exception_class_chain"] = ["ExecutableUnavailable"]
        return record
    command = (
        f"$r=Test-NetConnection -ComputerName '{host}' -Port 443 "
        "-WarningAction SilentlyContinue; if ($r.TcpTestSucceeded) { exit 0 } else { exit 1 }"
    )
    try:
        result = subprocess.run(
            [executable, "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            check=False,
            timeout=9,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return _exception_fields(record, exc)
    record["success"] = result.returncode == 0
    if result.returncode not in (0, 1):
        record["exception_class_chain"] = ["PowerShellExitError"]
    return record


async def _probe_httpx(host: str, url: str, *, trust_env: bool) -> dict[str, Any]:
    tool = f"httpx_trust_env_{str(trust_env).lower()}"
    record = _record(host, tool)
    if not trust_env and not _direct_probe_is_approved():
        record["exception_class_chain"] = ["SkippedProxyBypassRisk"]
        return record
    timeout = httpx.Timeout(connect=5.0, read=5.0, write=5.0, pool=5.0)
    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            verify=True,
            follow_redirects=False,
            trust_env=trust_env,
        ) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        return _exception_fields(record, exc)
    record["success"] = True
    record["http_status"] = response.status_code
    return record


async def _python_probes() -> list[dict[str, Any]]:
    records = []
    for host, url in TARGETS.items():
        records.append(await _probe_httpx(host, url, trust_env=True))
        records.append(await _probe_httpx(host, url, trust_env=False))
    return records


def run_diagnostic() -> list[dict[str, Any]]:
    """Perform bounded public probes; no provider credentials or response artefacts are read."""
    records = []
    for host, url in TARGETS.items():
        records.append(_probe_curl(host, url))
        records.append(_probe_test_net(host))
    records.extend(asyncio.run(_python_probes()))
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--execute", action="store_true", help="confirm bounded public HTTPS probes"
    )
    parser.add_argument("--report", type=Path, required=True, help="new JSON report destination")
    args = parser.parse_args(argv)
    if not args.execute:
        raise SystemExit("connectivity probes refused; pass --execute explicitly")
    if args.report.exists():
        raise SystemExit("report destination already exists; choose a new timestamped path")
    report = run_diagnostic()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(args.report), "probe_count": len(report)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
