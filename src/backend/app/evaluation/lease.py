"""The run lease's capability, held in memory and never formatted (record §7.1a, A-28).

The database stores only the capability's SHA-256; the token itself exists in the worker that
acquired it. It never reaches a log line, an exception message or a repr.
"""

from __future__ import annotations


class Capability:
    __slots__ = ("_token",)

    def __init__(self, token: str):
        self._token = token

    def reveal(self) -> str:
        """For a procedure argument only."""
        return self._token

    def __repr__(self) -> str:
        return "Capability(<redacted>)"

    __str__ = __repr__

    def __reduce__(self):  # never pickled into a task queue or a crash dump
        raise TypeError("a lease capability is not serialisable")
