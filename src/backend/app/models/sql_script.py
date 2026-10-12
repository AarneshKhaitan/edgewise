"""Split a SQL script into statements, respecting quotes, dollar quotes and comments.

Used by migrations that execute a script written out in an acceptance record, and by the gate that
applies the record's own text: both must split it the same way, or "the same SQL" means two things.
"""

from __future__ import annotations

import re

_DOLLAR_TAG = re.compile(r"\$[A-Za-z_]*\$")


def split_statements(script: str) -> list[str]:
    statements: list[str] = []
    buf: list[str] = []
    i, n = 0, len(script)
    while i < n:
        ch = script[i]
        if ch == "-" and script.startswith("--", i):  # line comment: dropped
            end = script.find("\n", i)
            i = n if end == -1 else end
            continue
        if ch == "'":  # string literal, '' is an escaped quote
            end = i + 1
            while True:
                end = script.index("'", end)
                if script.startswith("''", end):
                    end += 2
                    continue
                break
            buf.append(script[i : end + 1])
            i = end + 1
            continue
        if ch == "$":
            tag = _DOLLAR_TAG.match(script, i)
            if tag:
                close = script.index(tag.group(0), tag.end())
                buf.append(script[i : close + len(tag.group(0))])
                i = close + len(tag.group(0))
                continue
        if ch == ";":
            statement = "".join(buf).strip()
            if statement:
                statements.append(statement)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements
