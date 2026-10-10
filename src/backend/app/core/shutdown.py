"""Graceful-shutdown signal for the five non-API workers.

The API process is not wired here: Uvicorn owns its signal lifecycle.
POSIX handles SIGTERM and SIGINT. Windows handles SIGINT (Ctrl+C) and
CTRL_BREAK_EVENT (SIGBREAK) for a process started in its own process group;
Windows SIGTERM is forced termination and cannot be handled.
"""

from __future__ import annotations

import asyncio
import signal
import sys


class ShutdownSignal:
    def __init__(self) -> None:
        self._event = asyncio.Event()

    def request_shutdown(self) -> None:
        self._event.set()

    @property
    def requested(self) -> bool:
        return self._event.is_set()

    async def wait(self) -> None:
        await self._event.wait()

    def install(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        loop = loop or asyncio.get_running_loop()
        names = ["SIGINT", "SIGBREAK"] if sys.platform == "win32" else ["SIGTERM", "SIGINT"]
        for name in names:
            sig = getattr(signal, name)
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(self.request_shutdown))
