"""ResponseMetadata (Record 2.2): the versions a figure was produced under.

A figure whose versions are unknown cannot be compared with another figure -- CFG-01 and
evaluation compatibility both depend on this. Carried by exactly twelve operations.

Versions that do not exist yet are null, as the contract says: derivation and identity until
Wave 2, the detector until Wave 3. There is no configuration store until Wave 5 (UC8), so the
configuration version is a single provisional constant.
"""

from __future__ import annotations

from app.api.deps import Clock

CONFIG_VERSION = "cfg-1"  # provisional: no configuration store exists before Wave 5


def response_metadata(
    clock: Clock, *, run_id: int | None = None, manifest_ref: str | None = None
) -> dict:
    return {
        "generated_at": clock().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "config_version": CONFIG_VERSION,
        "derivation_version": None,
        "identity_version": None,
        "detector_version": None,
        "run_id": run_id,
        "manifest_ref": manifest_ref,
    }
