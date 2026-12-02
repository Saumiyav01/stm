"""CAL-SWITCH (proposal 5.4): does a store to CUR_TASK_CTXT_PTR mark the task-switch boundary?

The attribution rule says: pcs in the PendSV, SVCall or SysTick handler ranges are kernel; every
other event belongs to the task named by the most recent store to CUR_TASK_CTXT_PTR. CAL-SWITCH
requires that between that store and the PendSV exception return there are no non-kernel events.
This module evaluates that requirement for a given kernel range set; it does not choose the set.
The trace holds no stored values, so the identity of the new task is not observable here: the
"first non-kernel event after the return" is reported by function, not matched to a task.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from capstone import CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, Cs
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from ppe.oracle.calib_params import image_bytes
from ppe.qemu.memtrace import EventKind, TraceRecord

LITERAL_HANDLERS = ("PendSV", "SVCall", "SysTick")  # proposal 5.4, exported .symtab names
# FACT-CTXSTORE: the CUR_TASK_CTXT_PTR store is executed by a function outside these symbols
HANDLER_FN = re.compile(r"^_ZN6hopter9interrupt.*_handler17h[0-9a-f]{16}E$")


@dataclass(frozen=True)
class Func:
    name: str
    lo: int
    hi: int


def functions(elf: Path) -> list[Func]:
    """Sized FUNC symbols, Thumb bit cleared, sorted by address."""
    out: list[Func] = []
    with elf.open("rb") as f:
        symtab = ELFFile(f).get_section_by_name(".symtab")
        if not isinstance(symtab, SymbolTableSection):
            raise TypeError(f"{elf}: no .symtab")
        for s in symtab.iter_symbols():
            if s["st_info"]["type"] == "STT_FUNC" and s["st_size"] > 0:
                lo = int(s["st_value"]) & ~1
                out.append(Func(str(s.name), lo, lo + int(s["st_size"])))
    return sorted(out, key=lambda x: x.lo)


def func_at(funcs: Sequence[Func], pc: int) -> str:
    return next((f.name for f in funcs if f.lo <= pc < f.hi), "?")


def exception_return_pcs(elf: Path, funcs: Sequence[Func], handler: str) -> list[int]:
    """Instructions of `handler` that end it: `bx lr` and `pop {.., pc}`."""
    fn = next(f for f in funcs if f.name == handler)
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    out: list[int] = []
    for insn in md.disasm(image_bytes(elf, fn.lo, fn.hi - fn.lo), fn.lo):
        if (insn.mnemonic == "bx" and insn.op_str == "lr") or (
                insn.mnemonic.startswith("pop") and "pc" in insn.op_str):
            out.append(int(insn.address))
    return out


def literal_ranges(funcs: Sequence[Func]) -> list[Func]:
    return [f for f in funcs if f.name in LITERAL_HANDLERS]


def amended_ranges(funcs: Sequence[Func], trace: Sequence[TraceRecord], entry_pc: int,
                   return_pcs: Sequence[int]) -> list[Func]:
    """Literal handlers + hopter::interrupt::*_handler bodies + the function(s) that execute the
    CUR_TASK_CTXT_PTR store inside a PendSV span (found in the trace). Stores outside a span are
    ignored: boot code (`memset` zeroing .bss) also writes that address and is not kernel code.
    An amendment of 5.4, not part of it."""
    store_fns: set[str] = set()
    in_span = False
    for r in trace:
        if r.kind is EventKind.SITE and r.pc == entry_pc:
            in_span = True
        elif r.kind is EventKind.SITE and r.pc in return_pcs:
            in_span = False
        elif in_span and r.kind is EventKind.CTX_STORE:
            store_fns.add(func_at(funcs, r.pc))
    return [f for f in funcs
            if f.name in LITERAL_HANDLERS or HANDLER_FN.match(f.name) or f.name in store_fns]


@dataclass(frozen=True)
class SwitchResult:
    switches: int  # CTX stores inside a PendSV entry..return span
    stores_outside: int  # CTX stores outside any span (boot: scheduler start)
    stores_kernel: int  # of `switches`, stores whose own pc is in the kernel set
    nonkernel_between: Counter[str]  # events store..return outside the kernel set, by function
    switches_clean: int  # switches with zero such events
    first_after: Counter[str]  # first non-kernel event after the return, by function

    @property
    def passes(self) -> bool:
        return (self.switches > 0 and self.stores_kernel == self.switches
                and not self.nonkernel_between)


def check_switch(trace: Sequence[TraceRecord], funcs: Sequence[Func], kernel: Sequence[Func],
                 entry_pc: int, return_pcs: Sequence[int]) -> SwitchResult:
    """`trace` must log SITE events at `entry_pc` (PendSV's first instruction) and `return_pcs`."""
    def is_kernel(pc: int) -> bool:
        return any(f.lo <= pc < f.hi for f in kernel)

    in_span = False
    store_seen = False
    awaiting_first = False
    switches = outside = kernel_stores = clean = 0
    between: Counter[str] = Counter()
    first_after: Counter[str] = Counter()
    bad_this_switch = 0
    for r in trace:
        if awaiting_first and not is_kernel(r.pc) and r.kind is not EventKind.SITE:
            first_after[func_at(funcs, r.pc)] += 1
            awaiting_first = False
        if r.kind is EventKind.SITE and r.pc == entry_pc:
            in_span, store_seen = True, False
        elif r.kind is EventKind.SITE and r.pc in return_pcs and in_span:
            if store_seen and not bad_this_switch:
                clean += 1
            in_span, store_seen, bad_this_switch = False, False, 0
            awaiting_first = True
        elif r.kind is EventKind.CTX_STORE:
            if in_span:
                switches += 1
                kernel_stores += is_kernel(r.pc)
                store_seen = True
            else:
                outside += 1
        elif in_span and store_seen and not is_kernel(r.pc):
            between[func_at(funcs, r.pc)] += 1
            bad_this_switch += 1
    return SwitchResult(switches, outside, kernel_stores, between, clean, first_after)
