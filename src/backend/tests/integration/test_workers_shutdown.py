import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKERS = ["ingest", "dispatch", "detect", "explain", "notify"]
WIN = sys.platform == "win32"


pytestmark = pytest.mark.req("OPS-01", level="foundation")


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
        assert "worker.start" in proc.stdout.readline()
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
