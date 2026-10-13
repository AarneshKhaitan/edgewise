"""Contract lint (Wave 1 acceptance A0-0 to A0-7).

Asserts, with no route code involved:
  * the spec validates and contains exactly the 22 operations of the acceptance record (A0-0, A0-1)
  * every fixture validates against its schema, none is orphaned, every required state is covered (A0-2, A0-3)
  * bearerAuth on every /api/* operation with 401 and 501, and 403 on all of them
    except /api/me, where no condition could produce it (A0-4)
  * ResponseMetadata is defined once and reached by exactly the twelve operations of Record 2.2,
    and the CSV export declares the same fields (A0-5)
  * pagination is specified per Record 2.1 (A0-6)
  * the error code set is closed and every code has a documented response and a fixture (A0-7)
"""

import json
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate

API = Path(__file__).resolve().parents[1] / "docs" / "api"
METHODS = ("get", "put", "post", "delete", "patch")

# Record 2 (docs/testing/WAVE-01-ACCEPTANCE.md). Changing this list is changing the contract.
EXPECTED_OPERATIONS = {
    ("get", "/health"),
    ("get", "/ready"),
    ("get", "/api/discrepancies"),
    ("get", "/api/discrepancies/{id}"),
    ("get", "/api/feeds/health"),
    ("get", "/api/sessions"),
    ("get", "/api/sessions/{id}"),
    ("get", "/api/me"),
    ("get", "/api/backtests"),
    ("get", "/api/backtests/{id}"),
    ("post", "/api/backtests"),
    ("get", "/api/analytics"),
    ("get", "/api/exports/{run_id}.csv"),
    ("get", "/api/config"),
    ("put", "/api/config"),
    ("get", "/api/prefs"),
    ("put", "/api/prefs"),
    ("get", "/api/eval-datasets"),
    ("get", "/api/eval-datasets/{id}"),
    ("post", "/api/eval-datasets"),
    ("post", "/api/eval-datasets/{id}/freeze"),
    # revision 2.14 row 5: capture sessions requested from the dashboard
    ("get", "/api/capture-requests"),
    ("post", "/api/capture-requests"),
    ("get", "/api/eval-datasets/{id}/packet"),
}
# The record's prose says 17 paths; its own 22-operation table has 18 (13 new). The operation
# list is what A0-0 binds, so the path count is derived from it rather than asserted separately.
EXPECTED_PATH_COUNT = len({p for _, p in EXPECTED_OPERATIONS})

# Record 2.2: the twelve operations that carry ResponseMetadata in their JSON body.
METADATA_OPERATIONS = {
    ("get", "/api/discrepancies"),
    ("get", "/api/discrepancies/{id}"),
    ("get", "/api/feeds/health"),
    ("get", "/api/analytics"),
    ("get", "/api/sessions"),
    ("get", "/api/sessions/{id}"),
    ("get", "/api/backtests"),
    ("get", "/api/backtests/{id}"),
    ("get", "/api/config"),
    ("get", "/api/eval-datasets"),
    ("get", "/api/eval-datasets/{id}"),
    ("get", "/api/eval-datasets/{id}/packet"),
}
CSV_OPERATION = ("get", "/api/exports/{run_id}.csv")

# Record 2.3: the closed set.
ERROR_CODES = {
    "unauthenticated",
    "forbidden",
    "not_found",
    "conflict",
    "validation_failed",
    "unknown_filter",
    "invalid_cursor",
    "limit_too_large",
    "not_implemented",
    "dependency_unavailable",
}
PAGINATED = {
    ("get", "/api/discrepancies"),
    ("get", "/api/sessions"),
    ("get", "/api/backtests"),
    ("get", "/api/eval-datasets"),
}
# 401 and 501 can arise on any protected operation. 403 covers BOTH authorisation
# failures -- a principal whose profile is pending or absent (PROC-04, SEC-08) and a
# principal lacking privilege (SEC-02, SEC-03) -- so it is producible everywhere except
# /api/me, which must stay reachable so a pending principal can learn it is pending.
AUTH_STATUSES = {"401", "501"}
NO_403 = {"/api/me"}
METADATA_REF = "#/components/schemas/ResponseMetadata"


def operations(spec):
    return {
        (m, p): op for p, item in spec["paths"].items() for m, op in item.items() if m in METHODS
    }


def reaches(spec, node, target, seen=None):
    """True when `node` (a schema fragment) references `target`, following $refs transitively."""
    seen = set() if seen is None else seen
    if isinstance(node, dict):
        ref = node.get("$ref")
        if ref:
            if ref == target:
                return True
            if ref in seen or not ref.startswith("#/components/schemas/"):
                return False
            seen.add(ref)
            return reaches(spec, spec["components"]["schemas"][ref.rsplit("/", 1)[1]], target, seen)
        return any(reaches(spec, v, target, seen) for v in node.values())
    if isinstance(node, list):
        return any(reaches(spec, v, target, seen) for v in node)
    return False


def ok_json_schema(op):
    return (
        op.get("responses", {})
        .get("200", {})
        .get("content", {})
        .get("application/json", {})
        .get("schema", {})
    )


def check_inventory(spec, errors):
    ops = operations(spec)
    got = set(ops)
    errors += [
        f"A0-0 missing operation: {m.upper()} {p}" for m, p in sorted(EXPECTED_OPERATIONS - got)
    ]
    errors += [
        f"A0-0 unexpected operation: {m.upper()} {p}" for m, p in sorted(got - EXPECTED_OPERATIONS)
    ]
    if len(spec["paths"]) != EXPECTED_PATH_COUNT:
        errors.append(f"A0-0 expected {EXPECTED_PATH_COUNT} paths, found {len(spec['paths'])}")
    return ops


def check_security(spec, ops, errors):
    scheme = spec.get("components", {}).get("securitySchemes", {}).get("bearerAuth")
    if not scheme or scheme.get("type") != "http" or scheme.get("scheme") != "bearer":
        errors.append("A0-4 securitySchemes.bearerAuth (http bearer) is not declared")
    for (m, p), op in ops.items():
        label = f"{m.upper()} {p}"
        protected = p.startswith("/api/")
        has_security = any("bearerAuth" in s for s in op.get("security", []))
        if protected and not has_security:
            errors.append(f"A0-4 {label} does not apply bearerAuth")
        if not protected and op.get("security"):
            errors.append(f"A0-4 {label} must be unauthenticated")
        if protected:
            missing = AUTH_STATUSES - set(op["responses"])
            if missing:
                errors.append(f"A0-4 {label} does not document {sorted(missing)}")
            documents_403 = "403" in op["responses"]
            if p in NO_403 and documents_403:
                errors.append(
                    f"A0-4 {label} documents 403, but a pending principal is answered 200 "
                    "so that it can learn it is pending: nothing can produce 403 here"
                )
            if p not in NO_403 and not documents_403:
                errors.append(f"A0-4 {label} does not document 403")


def check_metadata(spec, ops, errors):
    schemas = spec["components"]["schemas"]
    if "ResponseMetadata" not in schemas:
        errors.append("A0-5 ResponseMetadata is not defined")
        return
    fields = set(schemas["ResponseMetadata"]["properties"])
    for name, schema in schemas.items():
        if name != "ResponseMetadata" and "config_version" in schema.get("properties", {}):
            errors.append(
                f"A0-5 {name} redefines ResponseMetadata fields instead of referencing it"
            )
    carriers = {
        key
        for key, op in ops.items()
        if key != CSV_OPERATION and reaches(spec, ok_json_schema(op), METADATA_REF)
    }
    errors += [
        f"A0-5 {m.upper()} {p} must carry ResponseMetadata"
        for m, p in sorted(METADATA_OPERATIONS - carriers)
    ]
    errors += [
        f"A0-5 {m.upper()} {p} must not carry ResponseMetadata"
        for m, p in sorted(carriers - METADATA_OPERATIONS)
    ]
    csv_fields = ops.get(CSV_OPERATION, {}).get("x-csv-metadata-fields")
    if set(csv_fields or []) != fields:
        errors.append(
            "A0-5 the CSV export must declare the ResponseMetadata fields (x-csv-metadata-fields)"
        )
    csv_fixture = API / "fixtures" / "export.run.csv"
    if not csv_fixture.exists():
        errors.append("A0-5 fixtures/export.run.csv is missing")
    else:
        text = csv_fixture.read_text(encoding="utf-8")
        for f in fields:
            if f"# {f}:" not in text:
                errors.append(f"A0-5 export.run.csv does not carry {f} inside the file")


def check_pagination(spec, ops, errors):
    params = spec["components"]["parameters"]
    limit = params.get("Limit", {}).get("schema", {})
    if limit.get("default") != 50 or limit.get("maximum") != 200:
        errors.append("A0-6 Limit must default to 50 with maximum 200")
    if "Cursor" not in params:
        errors.append("A0-6 Cursor parameter is not defined")
    for key in sorted(PAGINATED):
        op = ops.get(key, {})
        refs = {p.get("$ref") for p in op.get("parameters", [])}
        for need in ("#/components/parameters/Limit", "#/components/parameters/Cursor"):
            if need not in refs:
                errors.append(
                    f"A0-6 {key[0].upper()} {key[1]} does not take {need.rsplit('/', 1)[1]}"
                )
        if "422" not in op.get("responses", {}):
            errors.append(f"A0-6 {key[0].upper()} {key[1]} does not document 422")
    desc = spec["info"]["description"]
    for phrase in (
        "limit_too_large",
        "invalid_cursor",
        "opaque",
        "tie-breaker",
        "never silently clamped",
    ):
        if phrase not in desc:
            errors.append(f"A0-6 info.description does not state: {phrase}")


def check_errors(spec, ops, errors, fixture_codes):
    enum = set(spec["components"]["schemas"]["ErrorCode"]["enum"])
    if enum != ERROR_CODES:
        errors.append(
            f"A0-7 error code set is not the closed set: extra {sorted(enum - ERROR_CODES)}, "
            f"missing {sorted(ERROR_CODES - enum)}"
        )
    documented = {s for op in ops.values() for s in op["responses"]}
    for status in ("401", "403", "404", "409", "422", "501", "503"):
        if status not in documented:
            errors.append(f"A0-7 no operation documents {status}")
    errors += [
        f"A0-7 no fixture carries error code {c}" for c in sorted(ERROR_CODES - fixture_codes)
    ]


def check_wave2_discrepancy_contract(spec, errors):
    """B15/C-5/C-6: discrepancies are experimental and have no fabricated explanation job."""
    schemas = spec["components"]["schemas"]
    required = {"screening_label", "threshold_ref", "explanation_state"}
    for name in ("DiscrepancySummary", "DiscrepancyDetail"):
        schema = schemas.get(name, {})
        props = schema.get("properties", {})
        missing = required - set(schema.get("required", []))
        if missing:
            errors.append(f"B15 {name} does not require {sorted(missing)}")
        if props.get("screening_label", {}).get("enum") != ["experimental"]:
            errors.append(f"B15 {name}.screening_label must be experimental")
        if props.get("threshold_ref", {}).get("type") != "string":
            errors.append(f"B15 {name}.threshold_ref must be a string")
        if (
            props.get("explanation_state", {}).get("$ref")
            != "#/components/schemas/ExplanationState"
        ):
            errors.append(f"B15 {name}.explanation_state must use ExplanationState")
    # B19 (WAVE-04-ACCEPTANCE §8) re-expands what B15/B18 narrowed, through change control.
    if schemas.get("ExplanationState", {}).get("enum") != B19_STATES:
        errors.append(f"B19 ExplanationState must be exactly {B19_STATES}")
    if schemas.get("Classification", {}).get("enum") != B19_CLASSIFICATIONS:
        errors.append(f"B19 Classification must be exactly {B19_CLASSIFICATIONS}")
    attribution = schemas.get("DiscrepancyDetail", {}).get("properties", {}).get("attribution", {})
    if attribution.get("anyOf") != [
        {"$ref": "#/components/schemas/ExplanationAttribution"},
        {"type": "null"},
    ]:
        errors.append("B19 DiscrepancyDetail.attribution must be ExplanationAttribution or null")
    explained = schemas.get("ExplanationAttribution", {})
    if set(explained.get("required", [])) != {
        "classification",
        "confidence",
        "narrative",
        "evidence",
    }:
        errors.append(
            "B19 ExplanationAttribution must require classification, confidence, narrative, evidence"
        )
    if set(schemas.get("CitedEvidence", {}).get("required", [])) != {
        "source_id",
        "source_ref",
        "title",
        "available_at",
    }:
        errors.append(
            "B19 CitedEvidence must require source_id, source_ref, title (rev 2.14), available_at"
        )


B19_STATES = ["not_requested", "queued", "running", "done", "failed", "deferred"]
B19_CLASSIFICATIONS = ["information_driven", "liquidity_driven", "stale_pricing", "unresolved"]


def check_explanation_fixture(name, item, errors):
    """B19: attribution exists exactly when the job is done, and its result rules hold."""
    state = item.get("explanation_state")
    attribution = item.get("attribution")
    if (state == "done") != (attribution is not None):
        errors.append(
            f"B19 {name}: attribution must be present exactly when explanation_state is done"
        )
    if attribution is not None:
        unresolved = attribution["classification"] == "unresolved"
        if unresolved != (attribution["confidence"] is None):
            errors.append(f"B19 {name}: confidence is null exactly when unresolved")
        if not unresolved and not attribution["evidence"]:
            errors.append(f"B19 {name}: a supported classification cites evidence (VAL-05)")


B18_FIELDS = {
    "episode_id": {"type": "string"},
    "episode_revision": {"type": "integer", "minimum": 1},
    "episode_state": {"type": "string", "enum": ["open", "closed"]},
    "episode_close_reason": {
        "type": ["string", "null"],
        "enum": ["below_threshold_three_cycles", "scope_finalized", None],
    },
    "episode_opened_at": {"type": "string", "format": "date-time"},
    "revision_count": {"type": "integer", "minimum": 1},
    "mode": {"type": "string", "enum": ["live", "replay"]},
}


def check_wave3_episode_contract(spec, errors):
    """B18 (WAVE-03-ACCEPTANCE §8.1): every episode field is required, typed and enumerated."""
    schemas = spec["components"]["schemas"]
    for name in ("DiscrepancySummary", "DiscrepancyDetail"):
        schema = schemas.get(name, {})
        missing = set(B18_FIELDS) - set(schema.get("required", []))
        if missing:
            errors.append(f"B18 {name} does not require {sorted(missing)}")
        props = schema.get("properties", {})
        for field, expected in B18_FIELDS.items():
            actual = props.get(field, {})
            for key, value in expected.items():
                if actual.get(key) != value:
                    errors.append(
                        f"B18 {name}.{field}.{key} is {actual.get(key)!r}, expected {value!r}"
                    )


def check_episode_fixture(name, item, errors, *, live_only):
    missing = [f for f in B18_FIELDS if f not in item]
    if missing:
        errors.append(f"B18 {name} item {item.get('id')} omits {missing}")
        return
    if (item["episode_state"] == "open") != (item["episode_close_reason"] is None):
        errors.append(f"B18 {name} item {item['id']}: close reason must be null exactly while open")
    if item["episode_revision"] > item["revision_count"]:
        errors.append(f"B18 {name} item {item['id']} references a revision beyond revision_count")
    if live_only and item["mode"] != "live":
        errors.append(f"B18 {name} item {item['id']}: the live feed carries a replay record")


# B21 (WAVE-04-ACCEPTANCE §2.3, criterion B21-1): a dataset case carries every IN-04 field.
B21_CASE_FIELDS = [
    "discrepancy_id",
    "reference",
    "rationale",
    "evidence_ref",
    "labelled_at",
    "case_version",
]
B21_REFERENCES = [
    "information_driven",
    "liquidity_driven",
    "stale_pricing",
    "unresolved",
    "ambiguous",
]


def check_b21_dataset_contract(spec, errors):
    schemas = spec["components"]["schemas"]
    if schemas.get("EvalCaseInput", {}).get("required") != B21_CASE_FIELDS:
        errors.append(f"B21 EvalCaseInput must require exactly {B21_CASE_FIELDS}")
    stored = [*B21_CASE_FIELDS[:-1], "labeller_id", "case_version"]
    if schemas.get("EvalCase", {}).get("required") != stored:
        errors.append("B21 EvalCase must carry the IN-04 fields and the labeller")
    if schemas.get("ReferenceLabel", {}).get("enum") != B21_REFERENCES:
        errors.append(f"B21 ReferenceLabel must be exactly {B21_REFERENCES}")
    create = schemas.get("EvalDatasetCreate", {}).get("properties", {})
    if create.get("cases", {}).get("items", {}).get("$ref") != "#/components/schemas/EvalCaseInput":
        errors.append("B21 EvalDatasetCreate.cases must be EvalCaseInput")
    if "cases" not in schemas.get("EvalDatasetDetail", {}).get("required", []):
        errors.append("B21 EvalDatasetDetail must carry its cases")


def check_clv_fixture(name, data, errors):
    """Revision 2.12, decision 5: CLV is unavailable with its reason in Wave 4, never a number."""
    figures = data.get("figures") or data.get("analytics")
    if isinstance(figures, dict) and "clv" in figures:
        clv = figures["clv"]
        if clv["state"] != "unavailable" or clv["value"] is not None or not clv["reason"]:
            errors.append(f"decision 5 {name}: clv must be unavailable with a reason")


def main() -> int:
    spec = yaml.safe_load((API / "openapi.yaml").read_text(encoding="utf-8"))
    validate(spec)  # A0-1
    errors: list[str] = []
    ops = check_inventory(spec, errors)
    check_security(spec, ops, errors)
    check_metadata(spec, ops, errors)
    check_pagination(spec, ops, errors)
    check_wave2_discrepancy_contract(spec, errors)
    check_wave3_episode_contract(spec, errors)
    check_b21_dataset_contract(spec, errors)

    listed = {entry["file"] for entry in spec["x-fixtures"]}
    on_disk = {p.name for p in (API / "fixtures").glob("*.json")}
    errors += [f"fixture not listed in x-fixtures: {n}" for n in sorted(on_disk - listed)]
    errors += [f"x-fixtures lists a missing file: {n}" for n in sorted(listed - on_disk)]

    covered: set[str] = set()
    fixture_codes: set[str] = set()
    for entry in spec["x-fixtures"]:
        path = API / "fixtures" / entry["file"]
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        schema = {
            "$ref": f"#/components/schemas/{entry['schema']}",
            "components": spec["components"],
        }
        for err in Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(data):
            errors.append(f"A0-2 {entry['file']}: {err.message}")
        covered.update(entry["states"])
        check_clv_fixture(entry["file"], data, errors)
        if entry["schema"] == "DiscrepancyPage":
            for item in data.get("items", []):
                if item.get("screening_label") != "experimental" or not item.get("threshold_ref"):
                    errors.append(f"B15 {entry['file']} omits screening provenance")
                check_episode_fixture(entry["file"], item, errors, live_only=True)
        if entry["schema"] == "DiscrepancyDetail":
            check_explanation_fixture(entry["file"], data, errors)
            check_episode_fixture(entry["file"], data, errors, live_only=False)
        if entry["schema"] == "Error":
            code = data["error"]["code"]
            fixture_codes.add(code)
            if f"code_{code}" not in entry["states"]:
                errors.append(f"A0-7 {entry['file']} carries {code} but is not tagged code_{code}")
    check_errors(spec, ops, errors, fixture_codes)

    errors += [
        f"A0-3 no fixture covers required state: {s}"
        for s in spec["x-required-states"]
        if s not in covered
    ]
    for e in errors:
        print(f"CONTRACT FAILURE: {e}", file=sys.stderr)
    if not errors:
        print(
            f"contract ok: {len(ops)} operations on {len(spec['paths'])} paths, "
            f"{len(listed)} fixtures valid, {len(covered)} states covered, "
            f"{len(METADATA_OPERATIONS)} metadata carriers, {len(ERROR_CODES)} error codes"
        )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
