"""Contract lint: the spec validates, every fixture validates against its schema, no fixture is
orphaned, and every required UI state has a fixture (Phase 1 check 13)."""

import json
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate

API = Path(__file__).resolve().parents[1] / "docs" / "api"


def main() -> int:
    spec = yaml.safe_load((API / "openapi.yaml").read_text(encoding="utf-8"))
    validate(spec)
    errors: list[str] = []
    listed = {entry["file"] for entry in spec["x-fixtures"]}
    on_disk = {p.name for p in (API / "fixtures").glob("*.json")}
    errors += [f"fixture not listed in x-fixtures: {n}" for n in sorted(on_disk - listed)]
    errors += [f"x-fixtures lists a missing file: {n}" for n in sorted(listed - on_disk)]

    covered: set[str] = set()
    for entry in spec["x-fixtures"]:
        path = API / "fixtures" / entry["file"]
        if not path.exists():
            continue
        schema = {
            "$ref": f"#/components/schemas/{entry['schema']}",
            "components": spec["components"],
        }
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        for err in validator.iter_errors(json.loads(path.read_text(encoding="utf-8"))):
            errors.append(f"{entry['file']}: {err.message}")
        covered.update(entry["states"])

    errors += [f"no fixture covers required state: {s}" for s in spec["x-required-states"] if s not in covered]
    for e in errors:
        print(f"CONTRACT FAILURE: {e}", file=sys.stderr)
    if not errors:
        print(f"contract ok: {len(listed)} fixtures valid, states covered: {sorted(covered)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
