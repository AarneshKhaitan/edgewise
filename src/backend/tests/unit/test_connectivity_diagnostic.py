"""Connectivity comparisons use mocked transports in the test suite."""

import asyncio
import errno
import json
from types import SimpleNamespace

import pytest

from app.workers import connectivity_diagnostic as diagnostic


@pytest.mark.req("PROC-05", level="foundation")
def test_httpx_diagnostic_keeps_tls_verification_and_bounded_no_redirects(monkeypatch):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, _url):
            return SimpleNamespace(status_code=403)

    monkeypatch.setattr(diagnostic.httpx, "AsyncClient", Client)
    host, url = next(iter(diagnostic.TARGETS.items()))

    result = asyncio.run(diagnostic._probe_httpx(host, url, trust_env=True))

    assert result["success"] is True
    assert result["http_status"] == 403
    assert result["tls_verification"] == "enabled"
    assert calls[0]["verify"] is True
    assert calls[0]["follow_redirects"] is False
    assert calls[0]["trust_env"] is True
    assert calls[0]["timeout"].connect == 5
    assert calls[0]["timeout"].read == 5


@pytest.mark.req("PROC-05", level="foundation")
def test_httpx_direct_mode_is_exercised_only_after_proxy_guard_approves(monkeypatch):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, _url):
            return SimpleNamespace(status_code=200)

    monkeypatch.setattr(diagnostic, "_direct_probe_is_approved", lambda: True)
    monkeypatch.setattr(diagnostic.httpx, "AsyncClient", Client)
    host, url = next(iter(diagnostic.TARGETS.items()))

    result = asyncio.run(diagnostic._probe_httpx(host, url, trust_env=False))

    assert result["success"] is True
    assert calls[0]["trust_env"] is False
    assert calls[0]["verify"] is True
    assert calls[0]["follow_redirects"] is False


@pytest.mark.req("PROC-05", level="foundation")
def test_httpx_direct_comparison_is_skipped_when_it_would_bypass_configured_proxy(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "https://proxy.invalid")
    monkeypatch.setattr(
        diagnostic.httpx,
        "AsyncClient",
        lambda **_kwargs: pytest.fail("must not bypass a configured proxy"),
    )

    result = asyncio.run(
        diagnostic._probe_httpx(
            "gamma-api.polymarket.com",
            diagnostic.TARGETS["gamma-api.polymarket.com"],
            trust_env=False,
        )
    )

    assert result["tool"] == "httpx_trust_env_false"
    assert result["exception_class_chain"] == ["SkippedProxyBypassRisk"]
    assert result["success"] is False


@pytest.mark.req("PROC-05", level="foundation")
def test_direct_probe_guard_rejects_wininet_proxy_or_pac_configuration(monkeypatch):
    monkeypatch.setattr(diagnostic.os, "name", "nt")
    monkeypatch.setattr(diagnostic.shutil, "which", lambda name: name)
    outputs = iter(
        [
            SimpleNamespace(returncode=0, stdout="Direct access (no proxy server)."),
            SimpleNamespace(
                returncode=0,
                stdout=(
                    "ProxyEnable REG_DWORD 0x1\n"
                    "AutoConfigURL REG_SZ https://private.invalid/proxy.pac\n"
                ),
            ),
        ]
    )
    monkeypatch.setattr(diagnostic.subprocess, "run", lambda *_args, **_kwargs: next(outputs))

    assert diagnostic._direct_probe_is_approved() is False


@pytest.mark.req("PROC-05", level="foundation")
def test_direct_probe_guard_allows_only_explicit_no_proxy_configuration(monkeypatch):
    monkeypatch.setattr(diagnostic.os, "name", "nt")
    monkeypatch.setattr(diagnostic.shutil, "which", lambda name: name)
    outputs = iter(
        [
            SimpleNamespace(returncode=0, stdout="Direct access (no proxy server)."),
            SimpleNamespace(returncode=0, stdout="ProxyEnable REG_DWORD 0x0\n"),
        ]
    )
    monkeypatch.setattr(diagnostic.subprocess, "run", lambda *_args, **_kwargs: next(outputs))

    assert diagnostic._direct_probe_is_approved() is True


@pytest.mark.req("PROC-05", level="foundation")
def test_exception_report_contains_types_and_numeric_codes_only():
    secret = "https://host.invalid/path?apiKey=synthetic-secret"
    error = OSError(errno.ECONNREFUSED, secret)
    error.winerror = 10061
    record = diagnostic._exception_fields(diagnostic._record("host.invalid", "mock"), error)

    rendered = json.dumps(record)
    assert record["exception_class_chain"] == ["ConnectionRefusedError"]
    assert record["errno"] == errno.ECONNREFUSED
    assert record["winerror"] == 10061
    assert secret not in rendered
    assert "apiKey" not in rendered


@pytest.mark.req("PROC-05", level="foundation")
def test_curl_probe_uses_short_timeouts_and_keeps_only_status(monkeypatch):
    calls = []
    monkeypatch.setattr(diagnostic.shutil, "which", lambda _name: "curl.exe")
    monkeypatch.setattr(
        diagnostic.subprocess,
        "run",
        lambda args, **kwargs: (
            calls.append((args, kwargs))
            or SimpleNamespace(
                returncode=0, stdout="200", stderr="private-response-must-not-be-recorded"
            )
        ),
    )

    record = diagnostic._probe_curl(
        "gamma-api.polymarket.com", diagnostic.TARGETS["gamma-api.polymarket.com"]
    )

    assert record["success"] is True
    assert record["http_status"] == 200
    assert "private-response" not in json.dumps(record)
    args, kwargs = calls[0]
    assert args[args.index("--connect-timeout") + 1] == "5"
    assert args[args.index("--max-time") + 1] == "8"
    assert kwargs["timeout"] == 9
    assert "apiKey" not in " ".join(args)


@pytest.mark.req("PROC-05", level="foundation")
def test_windows_tcp_probe_uses_fixed_host_and_bounded_subprocess(monkeypatch):
    calls = []
    monkeypatch.setattr(diagnostic.os, "name", "nt")
    monkeypatch.setattr(diagnostic.shutil, "which", lambda _name: "powershell.exe")
    monkeypatch.setattr(
        diagnostic.subprocess,
        "run",
        lambda args, **kwargs: (
            calls.append((args, kwargs)) or SimpleNamespace(returncode=0, stdout="", stderr="")
        ),
    )

    record = diagnostic._probe_test_net("gamma-api.polymarket.com")

    assert record["success"] is True
    args, kwargs = calls[0]
    assert "gamma-api.polymarket.com" in " ".join(args)
    assert "-Port 443" in " ".join(args)
    assert kwargs["timeout"] == 9


@pytest.mark.req("PROC-05", level="foundation")
def test_diagnostic_aggregates_mocked_native_and_python_results(monkeypatch):
    monkeypatch.setattr(
        diagnostic,
        "_probe_curl",
        lambda host, _url: {"host": host, "tool": "curl.exe", "success": False},
    )
    monkeypatch.setattr(
        diagnostic,
        "_probe_test_net",
        lambda host: {"host": host, "tool": "Test-NetConnection", "success": False},
    )

    async def fake_httpx(host, _url, *, trust_env):
        return {"host": host, "tool": f"httpx_trust_env_{str(trust_env).lower()}", "success": False}

    monkeypatch.setattr(diagnostic, "_probe_httpx", fake_httpx)
    report = diagnostic.run_diagnostic()

    assert len(report) == 12
    assert {record["host"] for record in report} == set(diagnostic.TARGETS)
    assert {record["tool"] for record in report} == {
        "curl.exe",
        "Test-NetConnection",
        "httpx_trust_env_true",
        "httpx_trust_env_false",
    }


def test_diagnostic_cli_requires_explicit_execution(tmp_path):
    with pytest.raises(SystemExit, match="--execute"):
        diagnostic.main(["--report", str(tmp_path / "report.json")])
