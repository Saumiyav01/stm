"""Gate V3 (Phase P3 subset): memtrace plugin loads, traces, and is deterministic under icount."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from ppe.qemu import launch
from ppe.qemu.memtrace import EventKind, TraceRecord, plugin_for, read_trace, write_sites
from ppe.scanner.scan import scan_elf

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = ROOT / "plugins" / "memtrace"
CONFIGS = ["B0", "B1r"]
SRAM = range(0x20000000, 0x20020000)  # FACT-MEM
CCMRAM = range(0x10000000, 0x10010000)  # FACT-MEM
UNWIND_SVCS = {252, 253, 255}  # FACT-P01B, FACT-P01


@pytest.fixture(scope="session", autouse=True)
def built() -> None:
    for argv in (["make", "-C", str(ROOT), "elfs"], ["make", "-C", str(PLUGIN_DIR)]):
        r = subprocess.run(argv, check=False, capture_output=True, text=True)
        assert r.returncode == 0, f"{argv} failed:\n{r.stdout}\n{r.stderr}"


def elf_path(cfg: str) -> Path:
    return ROOT / "build" / "thumbv7em-none-eabihf" / cfg / "f10.elf"


def traced_run(cfg: str, tmp: Path, tag: str) -> tuple[Path, set[int]]:
    elf = elf_path(cfg)
    site_addrs = {s.addr for s in scan_elf(elf, "V3")}
    sites = tmp / f"{cfg}.sites"
    write_sites(sites, sorted(site_addrs))
    out = tmp / f"{cfg}.{tag}.trace"
    plugin = plugin_for(PLUGIN_DIR / "memtrace.so", elf, out, sites)
    res = launch.run(elf, timeout_s=60.0, plugin=plugin)
    assert not res.timed_out, "traced run hung"
    assert res.returncode == 0, f"exit {res.returncode}\n{res.stdout}\n{res.stderr}"
    return out, site_addrs


@pytest.mark.parametrize("cfg", CONFIGS)
def test_trace_nonempty_and_deterministic(cfg: str, tmp_path: Path) -> None:
    first, site_addrs = traced_run(cfg, tmp_path, "a")
    second, _ = traced_run(cfg, tmp_path, "b")
    assert first.read_bytes() == second.read_bytes(), "trace differs between identical runs"

    recs: list[TraceRecord] = read_trace(first)
    assert recs, "empty trace"
    kinds = {r.kind for r in recs}
    assert {EventKind.LOAD, EventKind.STORE, EventKind.SVC, EventKind.CTX_STORE} <= kinds

    insns = [r.insn for r in recs]
    assert insns == sorted(insns) and insns[0] >= 1, "instruction count must be monotonic"
    for r in recs:
        if r.kind in (EventKind.LOAD, EventKind.STORE, EventKind.CTX_STORE):
            assert r.addr in SRAM or r.addr in CCMRAM, f"access outside SRAM/CCMRAM: {r}"
            assert r.size in (1, 2, 4, 8)
        elif r.kind is EventKind.SVC:
            assert r.addr in UNWIND_SVCS, f"unexpected SVC number: {r}"
        elif r.kind is EventKind.SITE:
            assert r.pc in site_addrs
