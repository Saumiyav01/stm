"""Gate V1 rerun on f10m (proposal 4, 9): 12 builds, clean deterministic golden boots, exact
symbol and site inventories, and f10 baseline ELFs unchanged by the f10m target."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest
from ppe.qemu import launch
from ppe.qemu.memtrace import symbol_addrs
from ppe.scanner.inventory import scan_inventory

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "thumbv7em-none-eabihf"
CONFIGS = ["B0", "B1r", "B1c"]
CELLS = [f"{c}{h}{d}" for c in CONFIGS for h in ("", "-hog") for d in ("", "-deep")]
MARKERS = ("O1", "o1_read_entry", "o1_read_return", "o1_ckpt", "s_entry", "s_ckpt")
PERIODS = 20  # firmware/src/f10m.rs
# Frozen from the first inventory of these builds (pilot/V1_f10m_inventory.md): sites of `f10m`
# functions by class, and drop-glue sites of the guard of O1. `deep` adds six frames (six P).
APP_SITES = {"shallow": {"P": 3, "E": 1, "Pd": 2}, "deep": {"P": 9, "E": 1, "Pd": 2}}
BASELINES = [f"{c}{h}{d}" for c in ("B0", "B1r", "B1c", "B2c") for h in ("", "-hog")
             for d in ("", "-deep")]


@pytest.fixture(scope="session", autouse=True)
def built() -> None:
    for target in ("elfs", "f10m-elfs"):
        r = subprocess.run(["make", "-C", str(ROOT), target], check=False, capture_output=True,
                           text=True)
        assert r.returncode == 0, f"make {target} failed:\n{r.stdout}\n{r.stderr}"


def elf(cell: str) -> Path:
    return BUILD / f"f10m-{cell}" / "f10m.elf"


def test_twelve_distinct_builds() -> None:
    hashes = {hashlib.sha256(elf(c).read_bytes()).hexdigest() for c in CELLS}
    assert len(CELLS) == 12 and len(hashes) == 12


@pytest.mark.parametrize("cell", CELLS)
def test_clean_deterministic_golden_boot(cell: str) -> None:
    runs = [launch.run(elf(cell), timeout_s=60.0) for _ in range(2)]
    for r in runs:
        assert not r.timed_out and r.returncode == 0, f"{cell}: exit {r.returncode}\n{r.stdout}"
        frames = [ln for ln in r.stdout.splitlines() if ln.startswith("F ")]
        assert len(frames) == PERIODS, f"{cell}: {len(frames)} frames"
        assert "PPE f10m done" in r.stdout
    assert runs[0].stdout == runs[1].stdout, f"{cell}: golden boot is not deterministic"


@pytest.mark.parametrize("cell", CELLS)
def test_symbol_and_site_inventory(cell: str) -> None:
    syms = symbol_addrs(elf(cell))
    assert [m for m in MARKERS if m not in syms] == []
    inv = scan_inventory(elf(cell))
    assert all(s.dec is not None for s in inv.sites), "a site without a decision instruction"
    key = "deep" if cell.endswith("-deep") else "shallow"
    app: dict[str, int] = {}
    for s in inv.sites:
        if "_ZN4f10m" in s.func or "GenericMutexGuard$LT$f10m" in s.func:
            app[s.cls] = app.get(s.cls, 0) + 1
    assert app == APP_SITES[key], f"{cell}: {app}"


def test_f10_baseline_elfs_byte_identical() -> None:
    """`make elfs` output equals the hashes recorded before f10m existed (B0 is FACT-P01's)."""
    lines = (ROOT / "pilot" / "f10_baseline.sha256").read_text().splitlines()
    assert len(lines) == len(BASELINES) == 16
    for line in lines:
        digest, path = line.split()
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest, path
