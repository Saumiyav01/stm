"""Gate V2': injection equivalence per class on the `equiv` firmware (proposal 6.1-6.3).

Real QEMU runs: each site is run twice (natural trigger, injected panic) and compared field by
field. The gate fails if a class has fewer sites than the proposal requires or if any pair
differs outside the allowed differences of 6.2; it is never loosened.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from ppe.inject.equiv import CLASS_NAME, SiteResult
from ppe.inject.equiv_report import MIN_SITES, markdown, run_all, stats

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "memtrace" / "memtrace.so"
ELF = ROOT / "build" / "thumbv7em-none-eabihf" / "equiv" / "equiv.elf"
REPORT = ROOT / "pilot" / "V2p_equivalence.md"
SCRATCH = ROOT / "scratch" / "V2p"


@pytest.fixture(scope="session")
def results() -> list[SiteResult]:
    for argv in (["make", "-C", str(ROOT), "equiv-elf"], ["make", "-C", str(PLUGIN.parent)]):
        r = subprocess.run(argv, check=False, capture_output=True, text=True)
        assert r.returncode == 0, f"{argv} failed:\n{r.stdout}\n{r.stderr}"
    out = run_all(ELF, PLUGIN, SCRATCH)
    REPORT.write_text(markdown(out, ELF.relative_to(ROOT)))
    return out


@pytest.mark.parametrize("name", ["P", "X", "Pd", "E"])
def test_class_equivalence(results: list[SiteResult], name: str) -> None:
    (c,) = [s for s in stats(results) if s.name == name]
    assert c.sites >= MIN_SITES[name], f"{name}: {c.sites} sites, proposal 6.1 needs {MIN_SITES[name]}"
    bad = [f"{name}{r.index:02d}: {r.triage} {r.errors} "
           + "; ".join(f"{f.name}: {f.detail[:80]}" for f in r.fields if not f.ok)
           for r in results if CLASS_NAME[r.cls] == name and not r.passed]
    assert not bad, "\n".join(bad)
