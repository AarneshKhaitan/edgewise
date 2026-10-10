import io
import json

import pytest

from app.core.logging import configure_logging
from app.core.timing import timed

pytestmark = pytest.mark.req("PERF-08", level="foundation")


def test_timed_logs_duration_for_sync_and_async():
    buf = io.StringIO()
    configure_logging("test", "INFO", stream=buf)

    @timed("sync.op")
    def sync_op():
        return 1

    @timed("async.op")
    async def async_op():
        return 2

    import asyncio

    assert sync_op() == 1 and asyncio.run(async_op()) == 2
    events = [json.loads(line) for line in buf.getvalue().splitlines()]
    assert [e["event"] for e in events] == ["sync.op", "async.op"]
    assert all(isinstance(e["duration_ms"], float) for e in events)
