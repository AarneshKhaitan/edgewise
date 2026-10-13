"""Wave 4 exit item 10 and criterion D-8: every §10 criterion is owned by exactly one MR row of §14.

The Wave 3 check, re-run against the Wave 4 record, whose MR table carries its criteria in the last
column. No services; this reads the tracked record. MR-B was withdrawn (revision 2.11), so the rows
are MR-A, MR-C, MR-D and MR-E.
"""

import re
from pathlib import Path

import pytest

from tests.meta.test_wave3_record_and_b7 import ID, _expand, _section

pytestmark = pytest.mark.req("DATA-01", level="foundation")

ROOT = Path(__file__).resolve().parents[4]
RECORD = ROOT / "docs" / "testing" / "WAVE-04-ACCEPTANCE.md"


def defined_in_section_10(text: str) -> set[str]:
    ids: set[str] = set()
    for line in _section(text, 10).splitlines():
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if cells:
            ids |= set(re.findall(rf"^\*\*({ID})\*\*", cells[0]))
    return ids


def mr_rows(text: str) -> dict[str, set[str]]:
    rows = {}
    for line in _section(text, 14).splitlines():
        match = re.match(r"\| \*\*(MR-[A-E])\*\* \|", line)
        if match:
            criteria = line.rstrip().rstrip("|").rsplit("|", 1)[1]
            rows[match.group(1)] = {i for i in _expand(criteria) if not i.startswith("MR-")}
    return rows


def test_d8_every_section_10_criterion_appears_in_exactly_one_mr_row():
    text = RECORD.read_text(encoding="utf-8")
    defined, rows = defined_in_section_10(text), mr_rows(text)
    assert set(rows) == {"MR-A", "MR-C", "MR-D", "MR-E"}
    assert {"A-1", "A-43", "A-46", "C-23", "D-2", "D-8", "G-1", "B21-1"} <= defined
    placement = {i: [mr for mr, ids in rows.items() if i in ids] for i in sorted(defined)}
    problems = {i: mrs for i, mrs in placement.items() if len(mrs) != 1}
    assert problems == {}, problems
    unknown = set().union(*rows.values()) - defined
    assert unknown == set(), unknown  # no MR claims a criterion §10 does not define


def test_d8_the_check_detects_a_missing_criterion():
    text = RECORD.read_text(encoding="utf-8").replace("**A-43 to A-46**, ", "")
    rows = mr_rows(text)
    assert "A-44" not in set().union(*rows.values())
