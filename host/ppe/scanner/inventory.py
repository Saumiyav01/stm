"""Site inventory with decision instructions (proposal 3.1, 3.4, 7.1).

Sites are sink-entry edges of the instruction-level CFG. Classes: P (prologue `svc 255`,
FACT-P01), Pd (prologue `svc 254`, FACT-SVC254), E and X (calls or tail calls into a panic sink,
see `ppe.scanner.sinks`). `D` is the `in_drop` flag. For every site `dec(s)` is the guarding
conditional branch, the `it` instruction of a predicated exit or call (Lemma 1, caveat 3), or the
`tbb`/`tbh`; blocks with several predecessors are split per predecessor edge (caveat 4) and
counted. Sites without any guard (function entry, landing pad only) are kept with `dec=None`.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ppe.scanner.cfg import (
    SVC_PROLOGUES,
    Binary,
    Edge,
    Func,
    FuncCfg,
    Insn,
    build_cfg,
    load_binary,
)
from ppe.scanner.scan import in_drop_context, segments
from ppe.scanner.sinks import SinkClass, sink_class

SiteCls = Literal["P", "Pd", "E", "X"]
Via = Literal["svc", "call", "tail", "pred-call", "pred-tail", "cond-tail", "indirect-call"]


@dataclass(frozen=True)
class SiteRec:
    func: str  # mangled symbol of the containing function (f)
    offset: int  # o: offset of the diverting instruction (svc / call / tail branch) within f
    cls: SiteCls  # c
    in_drop: bool  # class D flag
    addr: int
    sink: str  # sink symbol path, or "svc#254"/"svc#255"
    via: Via
    dec: int | None  # address of dec(s); None = no guard exists
    dec_kind: str  # "bcond", "cbz", "it", "tbb", "entry", "no-predecessor", "cycle"
    direction: str  # "taken", "not-taken", "case", "executes"
    split: bool  # the guard comes from a multi-predecessor split (caveat 4)


@dataclass(frozen=True)
class Indirect:
    addr: int
    func: str
    mnemonic: str
    targets: tuple[int, ...]  # resolved from golden traces; empty = unresolved


@dataclass
class Inventory:
    elf: Path
    sites: list[SiteRec] = field(default_factory=list)
    indirect: list[Indirect] = field(default_factory=list)
    multi_pred_blocks: int = 0
    jump_tables_resolved: int = 0
    jump_tables_unresolved: int = 0
    ambiguous_sink_addrs: int = 0

    def by_class(self) -> Counter[str]:
        return Counter(s.cls for s in self.sites)

    def unresolved(self) -> list[Indirect]:
        return [i for i in self.indirect if not i.targets]


def sink_table(b: Binary) -> tuple[dict[int, SinkClass], dict[int, str], int]:
    """Entry address -> class and display name; folded helpers (FACT-SINKS) share an address."""
    classes: dict[int, set[SinkClass]] = {}
    names: dict[int, list[str]] = {}
    for f in b.funcs:
        c = sink_class(f.name)
        if c is not None:
            classes.setdefault(f.lo, set()).add(c)
            names.setdefault(f.lo, []).append("::".join(segments(f.name)))
    ambiguous = sum(len(c) > 1 for c in classes.values())
    return ({a: min(c) for a, c in classes.items()},  # E < X: ambiguous folds count as E
            {a: "|".join(sorted(n)) for a, n in names.items()}, ambiguous)


@dataclass(frozen=True)
class _Guard:
    dec: int | None
    kind: str
    direction: str
    split: bool = False


def _resolve(cfg: FuncCfg, e: Edge, seen: frozenset[int], multi: set[tuple[str, int]]
             ) -> list[_Guard]:
    if e.dec is not None:
        return [_Guard(e.dec, e.dec_kind, e.kind)]
    src = e.src
    preds = cfg.in_edges(src)
    if src in seen:
        return [_Guard(None, "cycle", "")]
    if not preds:
        return [_Guard(None, "entry" if src == 0 else "no-predecessor", "")]
    if len(preds) == 1:
        return _resolve(cfg, preds[0], seen | {src}, multi)
    multi.add((cfg.func.name, src))
    return [_Guard(g.dec, g.kind, g.direction, True) for p in preds
            for g in _resolve(cfg, p, seen | {src}, multi)]


def _block_guards(cfg: FuncCfg, blk: int, multi: set[tuple[str, int]]) -> list[_Guard]:
    preds = cfg.in_edges(blk)
    if not preds:
        return [_Guard(None, "entry" if blk == 0 else "no-predecessor", "")]
    out: list[_Guard] = []
    for e in preds:
        out += _resolve(cfg, e, frozenset({blk}), multi)
    return out


def _diverting(i: Insn, sinks: Mapping[int, SinkClass],
               resolved: Mapping[int, frozenset[int]]) -> tuple[SiteCls, int, Via] | None:
    """(class, sink entry address or svc number, via) when `i` diverts to a panic sink."""
    if i.kind == "svc" and i.target in SVC_PROLOGUES:
        return ("Pd" if i.target == 254 else "P"), i.target, "svc"
    pred = i.it_addr is not None
    t = i.target
    if t is not None and t in sinks:
        if i.kind == "call":
            return sinks[t], t, "pred-call" if pred else "call"
        if i.kind == "jump":
            return sinks[t], t, "pred-tail" if pred else "tail"
        if i.kind == "jump_cond":
            return sinks[t], t, "cond-tail"
    if i.kind == "call_ind":
        for t in sorted(resolved.get(i.addr, frozenset())):
            if t in sinks:
                return sinks[t], t, "indirect-call"
    return None


def scan_inventory(elf: Path, resolved: Mapping[int, frozenset[int]] | None = None) -> Inventory:
    """`resolved` maps an indirect transfer's address to the targets seen in golden traces."""
    res = resolved or {}
    b = load_binary(elf)
    sinks, names, ambiguous = sink_table(b)
    inv = Inventory(elf, ambiguous_sink_addrs=ambiguous)
    multi: set[tuple[str, int]] = set()
    seen: set[tuple[int, int | None, str]] = set()
    for f in b.funcs:
        cfg = build_cfg(b, f)
        _collect(inv, b, f, cfg, sinks, names, res, multi, seen)
    inv.multi_pred_blocks = len(multi)
    inv.sites.sort(key=lambda s: (s.addr, s.dec or 0, s.direction))
    inv.indirect.sort(key=lambda i: i.addr)
    return inv


def _collect(inv: Inventory, b: Binary, f: Func, cfg: FuncCfg, sinks: Mapping[int, SinkClass],
             names: Mapping[int, str], res: Mapping[int, frozenset[int]],
             multi: set[tuple[str, int]], seen: set[tuple[int, int | None, str]]) -> None:
    drop = in_drop_context(segments(f.name))
    for n, blk in enumerate(cfg.blocks):
        guards_cache: list[_Guard] | None = None
        for i in blk.insns:
            if i.kind in ("call_ind", "jump_ind"):
                inv.indirect.append(Indirect(i.addr, f.name, i.mnemonic,
                                             tuple(sorted(res.get(i.addr, frozenset())))))
            if i.kind == "tbl":
                if i.table:
                    inv.jump_tables_resolved += 1
                else:
                    inv.jump_tables_unresolved += 1
            hit = _diverting(i, sinks, res)
            if hit is None:
                continue
            cls, tgt, via = hit
            sink = f"svc#{tgt}" if via == "svc" else names.get(tgt, f"{tgt:#x}")
            if via in ("pred-call", "pred-tail") and i.it_addr is not None:
                guards = [_Guard(i.it_addr, "it", "executes")]
            elif via == "cond-tail":
                guards = [_Guard(i.addr, "bcond", "taken")]
            else:
                if guards_cache is None:
                    guards_cache = _block_guards(cfg, n, multi)
                guards = guards_cache
            for g in guards:
                key = (i.addr, g.dec, g.direction)
                if key in seen:
                    continue
                seen.add(key)
                inv.sites.append(SiteRec(f.name, i.addr - f.lo, cls, drop, i.addr, sink, via,
                                         g.dec, g.kind, g.direction, g.split))
