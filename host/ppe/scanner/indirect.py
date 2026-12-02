"""Resolve indirect transfers from golden traces (proposal 7.1 item 5, Lemma 1 caveat 1).

The memtrace plugin logs a SITE event whenever a listed pc executes (memtrace v1). Listing
every indirect transfer and every function entry gives, for an executed `blx rN`, the next
instruction's SITE event: that is the target. A transfer that never ran, or whose target is not a
function entry, stays unresolved; nothing is guessed.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ppe.qemu import launch
from ppe.qemu.memtrace import (
    EventKind,
    TraceRecord,
    plugin_for,
    read_trace,
    symbol_addrs,
    write_sites,
)
from ppe.scanner.cfg import Binary, load_binary


def indirect_sites(b: Binary) -> list[int]:
    return sorted(a for a, i in b.insns.items() if i.kind in ("call_ind", "jump_ind"))


def resolve_from_trace(trace: Sequence[TraceRecord], indirect: set[int], entries: set[int]
                       ) -> dict[int, frozenset[int]]:
    """`trace` holds SITE events for `indirect` and `entries`; targets follow one instruction on."""
    found: dict[int, set[int]] = {}
    pending: tuple[int, int] | None = None  # (insn count, pc) of the last indirect transfer
    for r in trace:
        if r.kind is not EventKind.SITE:
            continue
        if pending is not None and r.insn == pending[0] + 1 and r.pc in entries:
            found.setdefault(pending[1], set()).add(r.pc)
        pending = (r.insn, r.pc) if r.pc in indirect else None
    return {k: frozenset(v) for k, v in found.items()}


def golden_resolution(elf: Path, so: Path, workdir: Path, timeout_s: float = 60.0
                      ) -> dict[int, frozenset[int]]:
    """Run `elf` once under QEMU (the only launcher, ADR-003 flags) with the plugin."""
    b = load_binary(elf)
    ind = indirect_sites(b)
    entries = {f.lo for f in b.funcs}
    workdir.mkdir(parents=True, exist_ok=True)
    sites, out = workdir / "ind.sites", workdir / "ind.trace"
    write_sites(sites, sorted({*ind, *entries}))
    if "CUR_TASK_CTXT_PTR" in symbol_addrs(elf):
        plugin = plugin_for(so, elf, out, sites)
    else:  # a bare benchmark has no Hopter symbols; `entry` and `ctx` are optional plugin args
        plugin = launch.Plugin(so, (f"out={out}", f"sites={sites}"))
    res = launch.run(elf, timeout_s=timeout_s, plugin=plugin)
    if res.timed_out:
        raise TimeoutError(f"{elf}: golden run did not finish in {timeout_s}s")
    return resolve_from_trace(read_trace(out), set(ind), entries)
