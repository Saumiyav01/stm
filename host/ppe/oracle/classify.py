"""Outcome oracle (blueprint 5e) limited to what the evidence supports (pilot/P05).

Inputs: the run's RunRecord, its memtrace log, the golden memtrace log, the final RAM state and
the address of SHARED.owner. Never reads heartbeat counters or target logs. A pure function.
"""
from __future__ import annotations

from itertools import pairwise

from ppe.inject.layout import FinalState
from ppe.inject.qemu_replay import trigger_pc
from ppe.qemu.memtrace import CCMRAM, SRAM, EventKind, TraceRecord
from ppe.schemas.models import Outcome, RunRecord, Terminal

# Design tolerance (pilot/P05): a gap in lock activity may be twice the golden run's longest.
BLOCKED_FACTOR = 2
SVC_PREPARE, SVC_LAND = 252, 253  # FACT-P01B
_DATA = (EventKind.LOAD, EventKind.STORE, EventKind.CTX_STORE)


def _first(trace: list[TraceRecord], kind: EventKind, after: int, svc: int | None = None) -> int | None:
    """Instruction count of the first `kind` event (SVC: with number `svc`) at or after `after`."""
    return next((r.insn for r in trace if r.kind is kind and r.insn >= after
                 and (svc is None or r.addr == svc)), None)


def _lock_times(trace: list[TraceRecord], owner_addr: int) -> list[int]:
    """Each store to SHARED.owner is one lock acquire or release (FACT-OFF)."""
    return [r.insn for r in trace if r.kind is EventKind.STORE and r.addr == owner_addr]


def _max_gap(times: list[int]) -> int:
    return max((b - a for a, b in pairwise(times)), default=0)


def derive_label(terminal: Terminal, s_state: bool, recovered: bool | None) -> str:
    """One function from the tuple; never stored as the primary result."""
    if terminal == "T0a":
        return "T0a"
    if recovered:
        return "recovered, exposure unknown"  # exposure needs s_read, which is not derivable
    if s_state:
        return "safe but stuck"
    return "unsafe but running" if terminal == "none" else "unsafe and stuck"


def classify(record: RunRecord, trace: list[TraceRecord], golden: list[TraceRecord],
             final: FinalState, owner_addr: int) -> Outcome:
    point, prev = record.point, record.outcome
    t0 = point.n
    t1 = _first(trace, EventKind.UNWIND_ENTRY, 0)
    t2 = None if t1 is None else _first(trace, EventKind.SVC, t1, SVC_PREPARE)
    t3 = None if t2 is None else _first(trace, EventKind.SVC, t2, SVC_LAND)

    locks = _lock_times(trace, owner_addr)
    after = [t for t in locks if t >= t0]
    max_blocked = _max_gap([t0, *after, trace[-1].insn])
    l_others = max_blocked <= BLOCKED_FACTOR * _max_gap(_lock_times(golden, owner_addr))

    out_of_bounds = any(r.kind in _DATA and r.addr not in SRAM and r.addr not in CCMRAM
                        for r in trace)
    s_state = final.shared_owner == 0 and not out_of_bounds

    l_replacement: bool | None = None
    recovered: bool | None = None
    if point.config != "B0":  # B0 has no replacement and no recovery to evaluate
        pc = trigger_pc(point.site_id[:2], int(point.site_id[3:], 16))
        entries = sum(1 for r in trace if r.kind is EventKind.SITE and r.pc == pc)
        golden_entries = sum(1 for r in golden if r.kind is EventKind.SITE and r.pc == pc)
        # the injected hit never executes; a restarted body supplies the missing entry
        l_replacement = t3 is not None and entries >= golden_entries
        recovered = (prev.terminal == "none" and s_state and l_others and l_replacement
                     and len(locks) >= len(_lock_times(golden, owner_addr)))
    return Outcome(
        build_id=record.build_id, tool_version=record.tool_version,
        s_state=s_state, s_read=None, s_isolation=None,
        l_others=l_others, l_replacement=l_replacement, max_blocked_icount=max_blocked,
        d_out=None, missed_deadlines=None, recovered=recovered, terminal=prev.terminal,
        detected=None, t={"t0": t0, "t1": t1, "t2": t2, "t3": t3, "t4": None},
        label=derive_label(prev.terminal, s_state, recovered),
    )
