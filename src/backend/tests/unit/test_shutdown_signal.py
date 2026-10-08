import asyncio

import pytest

from app.core.shutdown import ShutdownSignal

pytestmark = pytest.mark.req("OPS-01", level="foundation")


async def test_request_shutdown_releases_waiter():
    s = ShutdownSignal()
    assert not s.requested
    waiter = asyncio.create_task(s.wait())
    await asyncio.sleep(0)
    assert not waiter.done()
    s.request_shutdown()
    await asyncio.wait_for(waiter, timeout=1)
    assert s.requested
