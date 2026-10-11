"""Wave 3 exit item 10 (criterion ids each in exactly one MR row) and B7-2 (the statistic unchanged,
`experimental` on every surface). No services; these read tracked files."""

import hashlib
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.req("DET-01", "DET-05", level="foundation")

ROOT = Path(__file__).resolve().parents[4]
RECORD = ROOT / "docs" / "testing" / "WAVE-03-ACCEPTANCE.md"
ID = r"[A-Z][A-Z0-9]*-\d+[a-z]?"


def _section(text: str, number: int) -> str:
    start = re.search(rf"^## {number} ", text, re.MULTILINE).start()
    end = re.search(rf"^## {number + 1} ", text, re.MULTILINE).start()
    return text[start:end]


def _expand(cell: str) -> set[str]:
    ids: set[str] = set()
    for first, last in re.findall(rf"\*?\*?({ID})\*?\*? to \*?\*?({ID})\*?\*?", cell):
        prefix, a = first.rsplit("-", 1)
        b = last.rsplit("-", 1)[1]
        ids |= {f"{prefix}-{n}" for n in range(int(a), int(b) + 1)}
    ids |= set(re.findall(ID, cell))
    return ids


def defined_in_section_10(text: str) -> set[str]:
    ids: set[str] = set()
    for line in _section(text, 10).splitlines():
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if not cells or set(cells[0]) <= {"-", " "} or cells[0] in {"#"}:
            continue
        first = re.findall(rf"\*\*({ID})\*\*", cells[0])
        if first:
            ids |= set(first)
        elif cells[0] == "Demo":  # "S-1 to S-7 of §8.3"
            ids |= _expand(cells[1])
    return ids


def mr_rows(text: str) -> dict[str, set[str]]:
    rows = {}
    for line in _section(text, 14).splitlines():
        match = re.match(r"\| \*\*(MR-[A-D])\*\* \|", line)
        if match:
            contents = line.split("|")[3]
            rows[match.group(1)] = {i for i in _expand(contents) if not i.startswith("MR-")}
    return rows


def test_every_section_10_criterion_appears_in_exactly_one_mr_row():
    text = RECORD.read_text(encoding="utf-8")
    defined, rows = defined_in_section_10(text), mr_rows(text)
    assert set(rows) == {"MR-A", "MR-B", "MR-C", "MR-D"}
    assert {"E-1", "E-16", "H-1b", "H-14", "R-1a", "B17-1", "S-7", "G-1"} <= defined
    placement = {i: [mr for mr, ids in rows.items() if i in ids] for i in sorted(defined)}
    problems = {i: mrs for i, mrs in placement.items() if len(mrs) != 1}
    assert problems == {}, problems


def test_the_check_detects_a_missing_criterion():
    text = RECORD.read_text(encoding="utf-8").replace("**H-1b**, **R-1a**", "**R-1a**")
    rows = mr_rows(text)
    assert "H-1b" not in set().union(*rows.values())


# --- B7-2 ----------------------------------------------------------------------------------------------------

# cross-venue-range-v1 exactly as Wave 2 shipped it (fix/wave2-detector-ordering), LF-normalised.
STATISTIC_SHA256 = "a8dbcd554a64af122778147f50fad2a0a168e5c6d2a008b23af88cc8f9a0afed"


def test_b7_2_cross_venue_range_v1_is_unchanged():
    source = (ROOT / "src" / "backend" / "app" / "detector" / "statistic.py").read_bytes()
    assert hashlib.sha256(source.replace(b"\r\n", b"\n")).hexdigest() == STATISTIC_SHA256, (
        "the detector statistic changed: only a baselined B7 decision may do that"
    )


@pytest.mark.parametrize(
    ("path", "needle"),
    [
        ("src/backend/app/detector/worker.py", 'detector_method: str = "cross-venue-range-v1"'),
        ("src/backend/app/detector/worker.py", "'experimental'"),
        ("src/backend/app/detector/episodes.py", "'experimental'"),
        (
            "src/backend/app/models/alembic/versions/0015_episodes_and_finalization.py",
            "screening_label = 'experimental'",
        ),
        ("docs/api/openapi.yaml", "screening_label: { type: string, enum: [experimental] }"),
        ("src/frontend/src/components/ScreeningBadge.tsx", "Experimental screening"),
        ("config/wave2/live-policy-v1.json", '"screening_label": "experimental"'),
    ],
)
def test_b7_2_every_surface_still_carries_experimental(path, needle):
    assert needle in (ROOT / path).read_text(encoding="utf-8")
