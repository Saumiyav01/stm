"""Gate V3' (proposal 5.5, 5.4, 5.1): the calibration matrix on real QEMU runs, CAL-SWITCH,
determinism-under-stops, the oracle-invalid rate and the golden runs. Writes
pilot/V3p_calibration.md. A failing criterion is a failing test; none is relaxed here.

Environment: PPE_V3P_GOLDEN_RUNS sets the golden runs executed per configuration (default 5).
The proposal asks for 1,000; QEMU is deterministic under ADR-003 so the golden runs are byte-
identical and the report says which of the 1,000 were executed and which are inferred. Set
PPE_V3P_GOLDEN_RUNS=1000 to execute all of them (about an hour).
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import pytest
from ppe.oracle.calib_report import Criterion, evaluate, render
from ppe.oracle.calib_run import V3pData, collect_v3p, default_workers

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "thumbv7em-none-eabihf"
PLUGIN = ROOT / "plugins" / "memtrace" / "memtrace.so"
REPORT = ROOT / "pilot" / "V3p_calibration.md"
GOLDEN_RUNS = int(os.environ.get("PPE_V3P_GOLDEN_RUNS", "5"))

# f10 baseline ELFs with `calib` disabled, as built before calib existed (FACT-P01: B0 808eb1cf).
BASELINE_SHA256 = {
    "B0": "808eb1cfc1b8cebc04341ae1d09da8e2fb92a8f2b21ced294b67a68f0524cff1",
    "B1r": "7dde87ca3bcf92faad61e78405a82bcaf177cb7edbf20b9e438f497125a45e86",
    "B1c": "50d61eeaab6bdfac1c7f9b10540da7ec1de41b261cdeae51477817a4757cb725",
}


def sh(argv: list[str], cwd: Path = ROOT) -> None:
    r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)
    assert r.returncode == 0, f"{argv} failed:\n{r.stdout}\n{r.stderr}"


@pytest.fixture(scope="session")
def v3p(tmp_path_factory: pytest.TempPathFactory) -> V3pData:
    sh(["make", "-C", str(PLUGIN.parent)])
    sh(["make", "calib-elfs"])
    data = collect_v3p(BUILD, PLUGIN, tmp_path_factory.mktemp("v3p"), GOLDEN_RUNS,
                       default_workers())
    REPORT.write_text(render(data))
    return data


def criterion(d: V3pData, prefix: str) -> Criterion:
    found = [c for c in evaluate(d) if c.name.startswith(prefix)]
    assert len(found) == 1, f"{prefix!r} matched {[c.name for c in found]}"
    return found[0]


def check(d: V3pData, prefix: str) -> None:
    c = criterion(d, prefix)
    assert c.ok, f"{c.name}: {c.detail}"


def test_baseline_elfs_unchanged_with_calib_disabled() -> None:
    """Adding the `calib` feature and binary must not change the f10 ELFs when it is off."""
    for cfg, want in BASELINE_SHA256.items():
        sh(["cargo", "build", "--release", "--features", f"qemu,{cfg}"], ROOT / "firmware")
        elf = ROOT / "firmware" / "target" / "thumbv7em-none-eabihf" / "release" / "f10"
        assert hashlib.sha256(elf.read_bytes()).hexdigest() == want, cfg


def test_tick_per_stop(v3p: V3pData) -> None:
    """FACT-TICKSTOP: two stops between the entry and return markers add exactly two ticks."""
    assert len(v3p.tick_deltas) >= 5
    assert set(v3p.tick_deltas) == {2}, sorted(set(v3p.tick_deltas))


def test_oracle_agrees_with_reference_model(v3p: V3pData) -> None:
    check(v3p, "oracle agrees with the reference model")


def test_every_accepted_read_inside_a_window_is_flagged(v3p: V3pData) -> None:
    check(v3p, "every accepted read inside a window")


def test_zero_flags_outside_windows(v3p: V3pData) -> None:
    check(v3p, "zero flags outside windows")


@pytest.mark.parametrize("cfg", ["B0", "B1r", "B1c"])
def test_zero_flags_over_golden_runs(v3p: V3pData, cfg: str) -> None:
    c = [x for x in evaluate(v3p)
         if x.name.startswith("zero flags over golden") and x.name.endswith(cfg)]
    assert len(c) == 1 and c[0].ok, c


def test_state_only_control_has_zero_read_violations(v3p: V3pData) -> None:
    check(v3p, "state-only control")


def test_double_reader_reads_once_inside_and_once_after(v3p: V3pData) -> None:
    check(v3p, "double reader: one read inside")


def test_double_reader_tail_cells_one_violation_one_valid_read(v3p: V3pData) -> None:
    check(v3p, "double reader, tail cells")


def test_double_reader_slot_cells_rejected_by_crc(v3p: V3pData) -> None:
    check(v3p, "double reader, slot cells")


def test_determinism_under_stops(v3p: V3pData) -> None:
    check(v3p, "determinism-under-stops")


def test_oracle_invalid_rate_within_budget(v3p: V3pData) -> None:
    check(v3p, "oracle-invalid rate")


def test_cal_switch_dynamic_extent(v3p: V3pData) -> None:
    check(v3p, "CAL-SWITCH, dynamic extent")


def test_cal_switch_literal_ranges_finding(v3p: V3pData) -> None:
    """FACT-CTXSTORE: under the literal symbol ranges the store is not kernel code."""
    check(v3p, "CAL-SWITCH, literal 5.4 ranges")


def test_report_written(v3p: V3pData) -> None:
    text = REPORT.read_text()
    assert text.startswith("# V3' calibration report")
    assert "Reads tested per cell group" in text and str(v3p.cells[0].cell.label) in text
