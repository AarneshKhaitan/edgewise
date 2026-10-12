from tests.conftest import _unknown_requirement_ids


def test_requirement_markers_unknown_to_registry_are_rejected():
    declared = {"DATA-01": "foundation", "DET-05": "foundation"}
    assert _unknown_requirement_ids(["DATA-01", "DET-05"], declared) == []
    assert _unknown_requirement_ids(["DET-05", "PROC-999"], declared) == ["PROC-999"]
