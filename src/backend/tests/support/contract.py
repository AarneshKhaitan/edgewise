"""Validate live responses against docs/api/openapi.yaml, so the contract is what is tested.

The expected schema comes from the spec, not from the implementation or from a fixture, so a
route that drifts from the contract fails here even if its own tests agree with it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator, FormatChecker

SPEC_PATH = Path(__file__).resolve().parents[4] / "docs" / "api" / "openapi.yaml"
FIXTURES = SPEC_PATH.parent / "fixtures"
SPEC: dict[str, Any] = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
METHODS = ("get", "put", "post", "delete", "patch")


def operations() -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (m, p): op for p, item in SPEC["paths"].items() for m, op in item.items() if m in METHODS
    }


def documented_statuses(method: str, path: str) -> set[str]:
    return set(operations()[(method, path)]["responses"])


def _response_schema(method: str, path: str, status: str) -> dict[str, Any]:
    response = operations()[(method, path)]["responses"][status]
    if "$ref" in response:  # a shared response such as #/components/responses/Forbidden
        response = SPEC["components"]["responses"][response["$ref"].rsplit("/", 1)[1]]
    return response["content"]["application/json"]["schema"]


def problems(method: str, path: str, status: int, body: Any) -> list[str]:
    """Why `body` does not satisfy what the contract documents for this status, if it does not."""
    key = str(status)
    if key not in documented_statuses(method, path):
        return [f"{method.upper()} {path} answered {status}, which the contract does not document"]
    schema = {"allOf": [_response_schema(method, path, key)], "components": SPEC["components"]}
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    return [e.message for e in validator.iter_errors(body)]


def assert_conforms(method: str, path: str, response) -> None:
    found = problems(method, path, response.status_code, response.json())
    assert not found, f"{method.upper()} {path} -> {response.status_code}: {found}"
