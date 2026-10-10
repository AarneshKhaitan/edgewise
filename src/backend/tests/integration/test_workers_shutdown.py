import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKERS = ["ingest", "dispatch", "detect", "explain", "notify"]
WIN = sys.platform == "win32"


pytestmark = pytest.mark.req("OPS-01", level="foundation")


# Generous on purpose. The bound exists to turn a hang into a failure, not to assert a
# startup-time property nobody specified: a cold import of pydantic-settings on a Windows
# machine with antivirus scanning the virtualenv measured 13 s against 2.5 s warm, and the
# venv carries every phase's dependencies. Anything under this is a pass.
START_TIMEOUT_S = 45


def _readline_within(proc: subprocess.Popen, seconds: float) -> str:
    """Read one line, or fail the test rather than hang the suite."""
    result: list[str] = []
    reader = threading.Thread(target=lambda: result.append(proc.stdout.readline()), daemon=True)
    reader.start()
    reader.join(seconds)
    if reader.is_alive():
        proc.kill()
        pytest.fail(f"no output from the worker within {seconds}s (hang, or it died silently)")
    if not result or not result[0]:
        _, err = proc.communicate(timeout=5)
        pytest.fail(f"worker exited rc={proc.returncode} without logging; stderr: {err}")
    return result[0]


@pytest.mark.parametrize("name", WORKERS)
def test_worker_logs_start_then_stop_and_exits_zero_within_5s(name):
    env = {**os.environ, "EDGEWISE_ENVIRONMENT": "development", "PYTHONUNBUFFERED": "1"}
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if WIN else 0
    proc = subprocess.Popen(
        [sys.executable, "-m", f"app.workers.{name}"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=flags,
    )
    try:
        # A blocking readline would hang indefinitely if the worker never printed, long
        # before the five-second shutdown window below was ever reached. Bound the wait.
        assert "worker.start" in _readline_within(proc, START_TIMEOUT_S), "no worker.start"
        # Windows SIGTERM is forced termination, so CTRL_BREAK_EVENT is used there.
        proc.send_signal(signal.CTRL_BREAK_EVENT if WIN else signal.SIGTERM)
        t0 = time.monotonic()
        out, _ = proc.communicate(timeout=5)
        assert time.monotonic() - t0 < 5
        assert proc.returncode == 0
        assert "worker.stop" in out
    finally:
        if proc.poll() is None:
            proc.kill()
