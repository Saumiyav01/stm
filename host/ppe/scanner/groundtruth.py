"""Ground truth from the same compilation's assembly (proposal 7.2) and the metrics of 7.4.

`G` is read from the `--emit=asm` output of the build that produced the linked ELF: prologue
`svc #255`/`svc #254` and branches, calls and tail calls whose operand is a panic sink symbol.
Offsets are not available in assembly, so a site is matched as the k-th of its class inside its
function; distinct diverting instructions are counted (a call reached through several guards is
still one site `(f, o, c)`, Section 3.1).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ppe.scanner.inventory import Inventory, SiteCls
from ppe.scanner.sinks import sink_class

_LABEL = re.compile(r"^([A-Za-z_][\w$.]*):")
_COND = "eq|ne|cs|hs|cc|lo|mi|pl|vs|vc|hi|ls|ge|lt|gt|le"
_BRANCH = re.compile(rf"^(?:bl|b|blx)(?:{_COND})?(?:\.[wn])?$")
_REGS = re.compile(r"^(?:r\d+|sp|lr|pc|ip|fp|sl|sb)$")
_SVC = re.compile(r"^svc\s+#(\d+)$")
CLASSES: tuple[SiteCls, ...] = ("P", "Pd", "E", "X")


def parse_asm(asm: Path) -> Counter[tuple[str, SiteCls]]:
    """Count diverting instructions per (function label, class) in a rustc `.s` file."""
    out: Counter[tuple[str, SiteCls]] = Counter()
    func = ""
    for raw in asm.read_text(errors="replace").splitlines():
        line = raw.split("//")[0].rstrip()
        m = _LABEL.match(line)
        if m and not m.group(1).startswith((".L", "$")):
            func = m.group(1)
            continue
        parts = line.strip().split(None, 1)
        if not func or len(parts) != 2:
            continue
        mnem, operand = parts[0], parts[1].strip()
        sv = _SVC.match(f"{mnem} {operand}")
        if sv and int(sv.group(1)) in (254, 255):
            out[(func, "Pd" if sv.group(1) == "254" else "P")] += 1
        elif _BRANCH.match(mnem) and not _REGS.match(operand) and not operand.startswith("."):
            cls = sink_class(operand)
            if cls is not None:
                out[(func, cls)] += 1
    return out


def asm_functions(asm: Path) -> set[str]:
    return {m.group(1) for line in asm.read_text(errors="replace").splitlines()
            if (m := _LABEL.match(line)) and not m.group(1).startswith((".L", "$"))}


@dataclass(frozen=True)
class Miss:
    func: str
    cls: SiteCls
    missing: int  # sites in G not found by the scanner
    explanation: str  # empty = unexplained


@dataclass(frozen=True)
class Spurious:
    func: str
    cls: SiteCls
    extra: int


@dataclass(frozen=True)
class ClassMetrics:
    cls: SiteCls
    found: int  # |F| over the functions of this compilation
    truth: int  # |G|
    matched: int  # |F ∩ G|
    misses: tuple[Miss, ...]
    spurious: tuple[Spurious, ...]

    @property
    def recall(self) -> float:
        return 1.0 if self.truth == 0 else self.matched / self.truth

    @property
    def precision(self) -> float:
        return 1.0 if self.found == 0 else self.matched / self.found


def compare(inv: Inventory, g: Counter[tuple[str, SiteCls]], asm_funcs: set[str],
            binary_funcs: Counter[str]) -> dict[SiteCls, ClassMetrics]:
    """Static precision and recall per class, restricted to functions defined in the asm.
    Sites in other functions (the rest of `core`, linked in) have no ground truth and are not
    counted in precision; their number is reported separately by the caller. A symbol that names
    more than one function in the binary (the bench crate's inline copy of a `core` function
    next to libcore's own copy, same mangled name) cannot be tied to the assembly: it is not
    scored in F or G, and the caller lists it."""
    scored = {fn for fn in asm_funcs if binary_funcs[fn] <= 1}
    g = Counter({k: v for k, v in g.items() if k[0] in scored})
    f: Counter[tuple[str, SiteCls]] = Counter()
    first = {s.addr: s for s in reversed(inv.sites)}
    for s in first.values():
        if s.func in scored:
            f[(s.func, s.cls)] += 1
    out: dict[SiteCls, ClassMetrics] = {}
    for c in CLASSES:
        keys = {k for k in (*f, *g) if k[1] == c}
        misses: list[Miss] = []
        spurious: list[Spurious] = []
        matched = 0
        for fn, _ in sorted(keys):
            nf, ng = f[(fn, c)], g[(fn, c)]
            matched += min(nf, ng)
            if ng > nf:
                why = ("function absent from the linked binary (removed by the linker or folded)"
                       if binary_funcs[fn] == 0 else "")
                misses.append(Miss(fn, c, ng - nf, why))
            elif nf > ng:
                spurious.append(Spurious(fn, c, nf - ng))
        out[c] = ClassMetrics(c, sum(f[k] for k in keys), sum(g[k] for k in keys), matched,
                              tuple(misses), tuple(spurious))
    return out
