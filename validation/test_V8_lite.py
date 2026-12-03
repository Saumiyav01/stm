"""Gate V8-lite (proposal 8.1): seeded bug 1, the positive control of H1.

Pass: bug 1 is flagged at >= 1 point by S_read, and no negative control is flagged. The negative
controls are the unseeded build at the same points and the seeded build with no fault (every
seeded point's stop-matched control). A failing gate is reported, never loosened (CLAUDE.md).
The dataset is pilot/V8_lite/points.jsonl, produced by
`make v8-elfs && python -m ppe.campaign.v8lite --tool-version <git describe> --out scratch/v8lite`.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from ppe.campaign.dryrun import load
from ppe.campaign.e1 import PointResult
from ppe.campaign.v8lite import BUILDS, count_role, markdown, passes, role_of

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "thumbv7em-none-eabihf"
DATA = ROOT / "pilot" / "V8_lite" / "points.jsonl"
REPORT = ROOT / "pilot" / "V8_lite.md"


@pytest.fixture(scope="module")
def rows() -> list[PointResult]:
    assert DATA.is_file(), f"{DATA} missing: run the V8-lite driver (see the module docstring)"
    return load(DATA)


def test_dataset_matches_the_current_builds(rows: list[PointResult]) -> None:
    ids = {hashlib.sha256((BUILD / b.name / "f10m.elf").read_bytes()).hexdigest() for b in BUILDS}
    assert {r.build_id for r in rows} <= ids
    for b in BUILDS:
        assert count_role(rows, b.role).points > 0, f"no points for {b.name}"


def test_every_point_records_its_no_fault_control(rows: list[PointResult]) -> None:
    assert all(r.ctl_s_read is not None for r in rows)
    assert all(role_of(r.site_func, r.config) in ("positive", "reported", "unseeded") for r in rows)


def test_report_is_written(rows: list[PointResult]) -> None:
    meta = json.loads((DATA.parent / "meta.json").read_text())
    REPORT.write_text(markdown(rows, list(meta["not_run"])))
    assert "Result:" in REPORT.read_text()


def test_seeded_bug_is_flagged_by_s_read(rows: list[PointResult]) -> None:
    assert count_role(rows, "positive").s_read_flagged >= 1


def test_unseeded_build_is_not_flagged(rows: list[PointResult]) -> None:
    neg = count_role(rows, "unseeded")
    assert neg.s_read_flagged == 0 and neg.ctl_flagged == 0


def test_seeded_build_without_fault_is_not_flagged(rows: list[PointResult]) -> None:
    assert all(r.ctl_s_read is not False for r in rows)


def test_gate_rule(rows: list[PointResult]) -> None:
    assert passes(rows)
