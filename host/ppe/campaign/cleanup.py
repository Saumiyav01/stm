"""Static cleanup of a function (proposal 3.2): which drop types its landing pads run.

An over-approximation of `.ARM.exidx`/`.ARM.extab` (not parsed here): a basic block is a cleanup
block when a path inside the function leads from it to a call of `_Unwind_Resume` or
`panic_in_cleanup`; the cleanup of the function is the ordered list of `drop_in_place<T>` callees
in its cleanup blocks. It is the whole function's list, not the list from one pc, so two points in
the same function share it. The result is a key for state classes, never evidence for a verdict.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from ppe.scanner.cfg import Binary, Func, build_cfg, load_binary

_HASH = re.compile(r"17h[0-9a-f]{16}E$")
RESUME = ("_Unwind_Resume", "panic_in_cleanup")
GUARD = "MutexGuard"


@dataclass(frozen=True)
class Cleanup:
    drops: tuple[str, ...]  # drop_in_place symbols (hash removed), in address order

    @property
    def guards(self) -> tuple[str, ...]:
        return tuple(d for d in self.drops if GUARD in d)

    @property
    def empty(self) -> bool:
        return not self.drops


def type_key(symbol: str) -> str:
    """Stable name of a drop glue: the mangled symbol without its 17h<hash>E suffix."""
    return _HASH.sub("", symbol)


def function_cleanup(b: Binary, f: Func, names: Mapping[int, str]) -> Cleanup:
    cfg = build_cfg(b, f)
    if not cfg.blocks:
        return Cleanup(())
    ends = {n for n, blk in enumerate(cfg.blocks)
            if any(i.kind in ("call", "jump") and i.target is not None
                   and any(r in names.get(i.target, "") for r in RESUME) for i in blk.insns)}
    reach = set(ends)
    changed = True
    while changed:
        changed = False
        for e in cfg.edges:
            if e.dst in reach and e.src not in reach:
                reach.add(e.src)
                changed = True
    drops: list[tuple[int, str]] = []
    for n in reach:
        for i in cfg.blocks[n].insns:
            name = names.get(i.target, "") if i.kind == "call" and i.target is not None else ""
            if "drop_in_place" in name:
                drops.append((i.addr, type_key(name)))
    return Cleanup(tuple(t for _, t in sorted(drops)))


@dataclass(frozen=True)
class CleanupMap:
    """Cleanup of every function of one ELF, by function symbol and by address."""

    by_name: dict[str, Cleanup]
    funcs: tuple[tuple[int, int, str], ...]  # (lo, hi, symbol), sorted

    def at(self, pc: int) -> tuple[str, Cleanup] | None:
        for lo, hi, name in self.funcs:
            if lo <= pc < hi:
                return name, self.by_name[name]
        return None


@cache
def cleanup_map(elf: Path) -> CleanupMap:
    b = load_binary(elf)
    names = {f.lo: f.name for f in b.funcs}
    by_name = {f.name: function_cleanup(b, f, names) for f in b.funcs}
    return CleanupMap(by_name, tuple((f.lo, f.hi, f.name) for f in b.funcs))


def kappa(cm: CleanupMap, frames: tuple[int, ...]) -> tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]:
    """Continuation signature (3.2): per frame (function, cleanup drops, guards), frames with an
    empty cleanup and no guards dropped. Return addresses of caller frames point after the call,
    so one byte is subtracted to stay inside the calling function."""
    out: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = []
    for n, pc in enumerate(frames):
        hit = cm.at(pc if n == 0 else pc - 1)
        if hit is None:
            continue
        name, c = hit
        if not c.empty:
            out.append((type_key(name), c.drops, c.guards))
    return tuple(out)
