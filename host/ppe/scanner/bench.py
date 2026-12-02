"""Gate R driver: scan the benchmark under each compiler setting and compare with the asm.

Per setting (proposal 7.3): site inventory by class, unresolved indirect transfers, static
precision and recall (7.4) against the same compilation's assembly, and the source annotations
(`PPE-SITE`) against the compiled counts, which is what changes under the compiler variation axis.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ppe.scanner.cfg import load_binary
from ppe.scanner.groundtruth import (
    CLASSES,
    ClassMetrics,
    asm_functions,
    compare,
    parse_asm,
)
from ppe.scanner.indirect import golden_resolution
from ppe.scanner.inventory import Inventory, SiteCls, scan_inventory

GATE_RECALL: dict[SiteCls, float] = {"P": 1.0, "Pd": 1.0, "X": 1.0, "E": 0.95}  # proposal 7.4
_ANNOT = re.compile(r"//\s*PPE-SITE\s+(E|X)\s+(\d+)")
_FN = re.compile(r"extern \"C\" fn (\w+)")


@dataclass(frozen=True)
class SettingResult:
    name: str
    inv: Inventory
    metrics: dict[SiteCls, ClassMetrics]
    outside_asm_sites: int  # sites in functions without ground truth (rest of core), not scored
    annotated: dict[str, Counter[str]]  # source annotation per function (E and X only)
    compiled: dict[str, Counter[str]]  # asm counts for the same functions
    duplicate_symbols: list[str]  # names of several binary functions: not scored
    golden_run: bool

    @property
    def unresolved(self) -> int:
        return len(self.inv.unresolved())


def source_annotations(main_rs: Path) -> dict[str, Counter[str]]:
    """`// PPE-SITE E 1` comments bind to the next `extern "C" fn name` (E and X only)."""
    out: dict[str, Counter[str]] = {}
    pending: Counter[str] = Counter()
    for line in main_rs.read_text().splitlines():
        m = _ANNOT.search(line)
        if m:
            pending[m.group(1)] += int(m.group(2))
            continue
        f = _FN.search(line)
        if f and pending:
            out[f.group(1)] = pending
            pending = Counter()
        elif line.startswith(("pub fn", "fn ", "impl")):
            pending = Counter()
    return out


def run_setting(name: str, build: Path, main_rs: Path, so: Path, workdir: Path,
                resolve: bool = True) -> SettingResult:
    elf, asm = build / "bench.elf", build / "bench.s"
    resolved = golden_resolution(elf, so, workdir / name) if resolve else None
    inv = scan_inventory(elf, resolved)
    g = parse_asm(asm)
    funcs = asm_functions(asm)
    binary = Counter(f.name for f in load_binary(elf).funcs)
    metrics = compare(inv, g, funcs, binary)
    dups = sorted(n for n in funcs if binary[n] > 1)
    outside = len({s.addr for s in inv.sites if s.func not in funcs})
    ann = source_annotations(main_rs)
    compiled = {fn: Counter({c: g[(fn, c)] for c in ("E", "X") if g[(fn, c)]}) for fn in ann}
    return SettingResult(name, inv, metrics, outside, ann, compiled, dups, resolve)


def gate_failures(r: SettingResult) -> list[str]:
    """Gate R: recall 1.0 for P, Pd, X and >= 0.95 for E; every miss explained."""
    out: list[str] = []
    for c in CLASSES:
        m = r.metrics[c]
        if m.recall < GATE_RECALL[c]:
            out.append(f"{r.name}: recall {c} = {m.recall:.3f} < {GATE_RECALL[c]}")
        out += [f"{r.name}: unexplained miss {x.func} {x.cls} x{x.missing}"
                for x in m.misses if not x.explanation]
    return out
