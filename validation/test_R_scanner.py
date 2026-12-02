"""Gate R (proposal 7.4): scanner recall on the annotated benchmark under compiler variation.

Recall 1.0 for P, Pd and X, at least 0.95 for E, every miss explained, against the same
compilation's assembly. Also checks the five scanner fixes of proposal 7.1 on real binaries.
"""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest
from ppe.qemu.memtrace import EventKind, TraceRecord
from ppe.scanner.bench import SettingResult, gate_failures, run_setting
from ppe.scanner.benchreport import F10Result, render, scan_f10
from ppe.scanner.indirect import resolve_from_trace
from ppe.scanner.inventory import scan_inventory

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = ROOT / "plugins" / "memtrace"
SETTINGS = ["O3", "O3-lto", "Os", "Os-lto"]
CONFIGS = ["B0", "B1r", "B1c", "B2c"]
REPORT = ROOT / "pilot" / "R_scanner_benchmark.md"
MAIN_RS = ROOT / "firmware" / "bench" / "src" / "main.rs"
B0_SHA_PREFIX = "808eb1cf"  # FACT-P01: the verified B0 baseline ELF


def run(argv: list[str]) -> None:
    r = subprocess.run(argv, check=False, capture_output=True, text=True)
    assert r.returncode == 0, f"{argv} failed:\n{r.stdout}\n{r.stderr}"


def f10_elf(cfg: str) -> Path:
    return ROOT / "build" / "thumbv7em-none-eabihf" / cfg / "f10.elf"


def objdump_count(elf: Path, svc: int) -> int:
    dis = subprocess.run(["arm-none-eabi-objdump", "-d", "--no-show-raw-insn", str(elf)],
                         capture_output=True, text=True, check=True).stdout
    return sum(1 for ln in dis.splitlines() if f"\tsvc\t{svc}\t" in ln)


@pytest.fixture(scope="session")
def results(tmp_path_factory: pytest.TempPathFactory) -> dict[str, SettingResult]:
    run(["make", "-C", str(ROOT), "bench-elfs"])
    run(["make", "-C", str(PLUGIN_DIR)])
    work = tmp_path_factory.mktemp("R")
    so = PLUGIN_DIR / "memtrace.so"
    return {n: run_setting(n, ROOT / "build" / "bench" / n, MAIN_RS, so, work) for n in SETTINGS}


@pytest.fixture(scope="session")
def f10(tmp_path_factory: pytest.TempPathFactory) -> dict[str, F10Result]:
    run(["make", "-C", str(ROOT), "elfs"])
    work = tmp_path_factory.mktemp("R10")
    so = PLUGIN_DIR / "memtrace.so"
    return {c: scan_f10(c, f10_elf(c), so, work) for c in CONFIGS}


@pytest.mark.parametrize("setting", SETTINGS)
def test_gate_r_recall_and_explained_misses(results: dict[str, SettingResult], setting: str) -> None:
    assert gate_failures(results[setting]) == []


@pytest.mark.parametrize("setting", SETTINGS)
def test_every_class_is_exercised(results: dict[str, SettingResult], setting: str) -> None:
    by = results[setting].inv.by_class()
    assert all(by[c] > 0 for c in ("P", "Pd", "E", "X")), by
    assert any(s.in_drop for s in results[setting].inv.sites)  # class D flag


@pytest.mark.parametrize("setting", SETTINGS)
def test_decision_instruction_for_every_benchmark_site(results: dict[str, SettingResult],
                                                       setting: str) -> None:
    r = results[setting]
    bench = [s for s in r.inv.sites if s.func.startswith("bench") and s.cls in ("E", "X")]
    assert bench and all(s.dec is not None for s in bench), [s for s in bench if s.dec is None]


@pytest.mark.parametrize("setting", SETTINGS)
def test_tail_call_and_it_predicated_call(results: dict[str, SettingResult], setting: str) -> None:
    sites = {s.func: s for s in results[setting].inv.sites if s.func.startswith("bench_asm")}
    tail, itc = sites["bench_asm_tail"], sites["bench_asm_it_call"]
    assert (tail.cls, tail.via, tail.dec_kind, tail.direction) == ("X", "tail", "bcond", "not-taken")
    assert (itc.cls, itc.via, itc.dec_kind) == ("X", "pred-call", "it")


@pytest.mark.parametrize("setting", SETTINGS)
def test_unresolved_indirect_transfers_are_reported(results: dict[str, SettingResult],
                                                    setting: str) -> None:
    r = results[setting]
    assert r.golden_run and len(r.inv.indirect) >= len(r.inv.unresolved()) > 0
    assert all(not i.targets for i in r.inv.unresolved())


def test_indirect_targets_come_from_the_trace_only() -> None:
    def site(insn: int, pc: int) -> TraceRecord:
        return TraceRecord(insn, pc, 0, EventKind.SITE, 0)

    trace = [site(10, 0x100), site(11, 0x200), site(50, 0x100), site(60, 0x200)]
    got = resolve_from_trace(trace, {0x100}, {0x200})
    assert got == {0x100: frozenset({0x200})}  # the second blx is followed 10 insns later: no
    assert resolve_from_trace([site(10, 0x100)], {0x100}, {0x200}) == {}


def test_scan_is_deterministic(results: dict[str, SettingResult]) -> None:
    elf = ROOT / "build" / "bench" / "O3" / "bench.elf"
    assert scan_inventory(elf).sites == scan_inventory(elf).sites


@pytest.mark.parametrize("cfg", CONFIGS)
def test_f10_prologue_classes_match_objdump(f10: dict[str, F10Result], cfg: str) -> None:
    by = f10[cfg].inv.by_class()
    assert by["P"] == objdump_count(f10_elf(cfg), 255)
    assert by["Pd"] == objdump_count(f10_elf(cfg), 254) == 27  # FACT-SVC254
    assert by["E"] > 0 and by["X"] > 0 and f10[cfg].inv.indirect


def test_baseline_elf_untouched() -> None:
    sha = hashlib.sha256(f10_elf("B0").read_bytes()).hexdigest()
    assert sha.startswith(B0_SHA_PREFIX)  # FACT-P01


def test_report_written(results: dict[str, SettingResult], f10: dict[str, F10Result]) -> None:
    checks = [f"{c}: svc 255 objdump {objdump_count(f10_elf(c), 255)}, scanner P "
              f"{f10[c].inv.by_class()['P']}; svc 254 objdump {objdump_count(f10_elf(c), 254)}, "
              f"scanner Pd {f10[c].inv.by_class()['Pd']}" for c in CONFIGS]
    text = render([results[n] for n in SETTINGS], [f10[c] for c in CONFIGS], checks)
    REPORT.write_text(text)
    assert "Gate R: PASS" in text, text[:600]
