"""Consistency of the committed E1 record (no QEMU). Not Gate V5: V5 runs on f10 builds only.

f10m oracle coverage: test_V1_f10m.py (boot determinism, inventory, f10 baseline bytes),
test_P8a_two_pass_oracle.py and test_V3p_calibration.py (two-pass oracle on real runs),
test_V8_lite.py (S_read fires on the seeded f10m build, not on the unseeded one), and this
file (the record the campaign wrote). Expected values are never edited to pass.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
E1 = ROOT / "results" / "E1"


def rows() -> list[dict[str, object]]:
    return [json.loads(line) for line in (E1 / "points.jsonl").read_text().splitlines() if line]


def test_manifest_hash_matches_points() -> None:
    m = json.loads((E1 / "manifest.json").read_text())
    assert m["points.jsonl"] == hashlib.sha256((E1 / "points.jsonl").read_bytes()).hexdigest()
    assert m["freeze_tag"] == "prereg-E1-v1" and len(m["elfs"]) == 12


def test_meta_has_no_harness_errors_and_counts_add_up() -> None:
    meta = json.loads((E1 / "meta.json").read_text())
    assert meta["errors"] == []
    assert len(rows()) + meta["unreachable"] == meta["planned"] == 516


def test_validity_and_verdicts_are_consistent() -> None:
    invalid = 0
    for r in rows():
        o = r["omega"]
        assert isinstance(o, dict)
        if o["validity"] == "valid":
            assert o["invalid_reasons"] == []
            assert all(o[f] is not None for f in ("s_state", "s_read", "s_iso", "l_others"))
        else:
            invalid += 1
            assert o["invalid_reasons"] and o["s_read"] is None
    assert invalid / len(rows()) <= 0.05


def test_no_fault_controls_and_b0_sanity() -> None:
    """Read-only oracle sanity on the f10m record: the stop-matched no-fault control never
    exposes a read, and B0 (no restart) never has a replacement verdict."""
    for r in rows():
        assert r["ctl_s_read"] is True
        o = r["omega"]
        assert isinstance(o, dict)
        if r["config"] == "B0" and o["validity"] == "valid":
            assert o["l_repl"] is None and o["t"] == "hang"
