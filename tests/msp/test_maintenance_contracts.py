"""Public downstream APIs remain auditable."""

import msp.api as api


def test_merge_components():
    entries = {"0": {"merge_target": "1"}, "1": {"merge_target": None}}
    assert api.components(entries) == {"0": ["0", "1"], "1": ["0", "1"]}


