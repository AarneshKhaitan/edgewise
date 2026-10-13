"""Read WAVE-04-ACCEPTANCE.md's own DDL (record §15, item 11; §17).

§17 is MR-A's executable form. The narrative sections (§4–§6) quote the same objects; this module
pairs each narrative `CREATE` of an MR-A object with its §17 statement so a test can hold the two
equal, and hands the §17 script to the gate that applies it to an empty database.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.models.sql_script import split_statements

ROOT = Path(__file__).resolve().parents[4]
RECORD = ROOT / "docs" / "testing" / "WAVE-04-ACCEPTANCE.md"
_SQL = re.compile(r"```sql\n(.*?)```", re.DOTALL)
_CREATE = re.compile(
    r"^CREATE\s+(?:UNIQUE\s+INDEX|INDEX|CONSTRAINT\s+TRIGGER|TRIGGER|TABLE|FUNCTION)\s+(\w+)",
    re.IGNORECASE,
)


def record_text() -> str:
    return RECORD.read_text(encoding="utf-8")


APPENDICES = {17: "## 17 MR-A — the executable DDL", 18: "## 18 MR-C — the executable DDL"}


def appendix(text: str | None = None, number: int = 17) -> str:
    """One MR's executable appendix, up to the next top-level section (or the end)."""
    text = record_text() if text is None else text
    start = text.index(APPENDICES[number])
    following = re.search(r"^## \d+ ", text[start + 3 :], re.MULTILINE)
    return text[start : start + 3 + following.start()] if following else text[start:]


def script(number: int, text: str | None = None) -> str:
    """An appendix's sql blocks, concatenated exactly as its migration embeds them."""
    return "\n".join(b.rstrip() + "\n" for b in _SQL.findall(appendix(text, number)))


def mr_a_script(text: str | None = None) -> str:
    return script(17, text)


def mr_c_script(text: str | None = None) -> str:
    return script(18, text)


def created_objects(script: str) -> dict[str, str]:
    """name -> statement, for every CREATE in a script."""
    out = {}
    for statement in split_statements(script):
        match = _CREATE.match(statement)
        if match:
            out[match.group(1)] = statement
    return out


def narrative_statements(text: str | None = None) -> list[str]:
    """Every CREATE statement quoted in the narrative sections (everything before §16)."""
    text = record_text() if text is None else text
    narrative = text[: text.index("## 16 Change log")]
    found = []
    for block in _SQL.findall(narrative):
        try:
            statements = split_statements(block)
        except ValueError:  # an excerpt with an unterminated quote is prose, not DDL
            continue
        found += [s for s in statements if _CREATE.match(s)]
    return found


def normalize(statement: str, *, drop_constraint_names: bool = False) -> str:
    """Whitespace-insensitive, comment-free; optionally ignoring `CONSTRAINT <name>` labels.

    The narrative may leave a CHECK unnamed where §17 names it so a refusal test can assert which
    one fired; the name is a label, the predicate is the specification.
    """
    stripped = "\n".join(split_statements(statement))  # drops comments outside quoted bodies
    if drop_constraint_names:
        stripped = re.sub(r"\bCONSTRAINT\s+\w+\s+(?=CHECK|UNIQUE|FOREIGN|PRIMARY)", "", stripped)
    collapsed = re.sub(r"\s+", " ", stripped)
    return re.sub(r"\s*([,()])\s*", r"\1", collapsed).strip()
