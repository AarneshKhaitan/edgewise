"""Pytest plugin used only by the path-collection subprocess: dump every @path marker as JSON."""

import json
import os


def pytest_collection_modifyitems(items):
    out = os.environ.get("EDGEWISE_PATH_MARKER_OUT")
    if not out:
        return
    rows = []
    for item in items:
        for mark in item.iter_markers("path"):
            if len(mark.args) == 2:
                rows.append([item.nodeid, str(mark.args[0]), str(mark.args[1])])
            else:
                rows.append([item.nodeid, "<malformed>", "<malformed>"])
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(rows, fh)
