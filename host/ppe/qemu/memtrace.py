"""memtrace plugin wiring and trace reader. Record layout: plugins/memtrace/memtrace.c."""
from __future__ import annotations

import re
import struct
from enum import IntEnum
from pathlib import Path
from typing import NamedTuple

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from ppe.qemu.launch import Plugin

MAGIC = b"PPEMTR01"
_REC = struct.Struct("<QIIBB")  # insn, pc, addr, kind, size
_CTX_SYMBOL = "CUR_TASK_CTXT_PTR"  # FACT-P05
ENTRY_SYMBOL = re.compile(r"^_ZN6hopter6unwind6unwind18start_unwind_entry17h[0-9a-f]{16}E$")  # FACT-P01B


SRAM = range(0x20000000, 0x20020000)  # FACT-MEM
CCMRAM = range(0x10000000, 0x10010000)  # FACT-MEM
BITBAND_ALIAS = range(0x22000000, 0x24000000)  # FACT-BITBAND


class EventKind(IntEnum):
    LOAD = 1
    STORE = 2
    CTX_STORE = 3  # store to CUR_TASK_CTXT_PTR
    SITE = 4
    UNWIND_ENTRY = 5
    SVC = 6  # `addr` holds the SVC number
    ALIAS = 7  # load/store in the SRAM bit-band alias range (FACT-BITBAND); `addr` = alias address


class TraceRecord(NamedTuple):
    insn: int  # instructions executed so far, including this one
    pc: int
    addr: int
    kind: EventKind
    size: int


def read_trace(path: Path) -> list[TraceRecord]:
    data = path.read_bytes()
    if data[: len(MAGIC)] != MAGIC:
        raise ValueError(f"{path}: bad magic")
    body = data[len(MAGIC) :]
    if len(body) % _REC.size:
        raise ValueError(f"{path}: truncated record ({len(body)} bytes of records)")
    return [
        TraceRecord(insn, pc, addr, EventKind(kind), size)
        for insn, pc, addr, kind, size in _REC.iter_unpack(body)
    ]


def last_insn(path: Path) -> int | None:
    """Instruction count of the last complete record written so far (the plugin buffers its
    output, so this lags the guest by at most one buffer)."""
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return None
    n = (size - len(MAGIC)) // _REC.size
    if n <= 0:
        return None
    with path.open("rb") as f:
        f.seek(len(MAGIC) + (n - 1) * _REC.size)
        insn: int = _REC.unpack(f.read(_REC.size))[0]
    return insn


def read_trace_events(path: Path) -> list[TraceRecord]:
    """`read_trace` without the LOAD and STORE records, read in chunks: a hung run logs tens of
    millions of them and the full list would not fit in memory."""
    keep = {int(k) for k in EventKind} - {int(EventKind.LOAD), int(EventKind.STORE)}
    out: list[TraceRecord] = []
    with path.open("rb") as f:
        if f.read(len(MAGIC)) != MAGIC:
            raise ValueError(f"{path}: bad magic")
        while chunk := f.read(_REC.size * 65536):
            if len(chunk) % _REC.size:
                raise ValueError(f"{path}: truncated record")
            out += [TraceRecord(insn, pc, addr, EventKind(kind), size)
                    for insn, pc, addr, kind, size in _REC.iter_unpack(chunk) if kind in keep]
    return out


def symbol_addrs(elf: Path) -> dict[str, int]:
    with elf.open("rb") as f:
        symtab = ELFFile(f).get_section_by_name(".symtab")
        if not isinstance(symtab, SymbolTableSection):
            raise TypeError(f"{elf}: no .symtab")
        return {str(s.name): int(s["st_value"]) for s in symtab.iter_symbols()}


def unwind_entry(syms: dict[str, int], elf: Path) -> int:
    """Symbol value of start_unwind_entry (Thumb bit set, FACT-P01B)."""
    entries = [a for n, a in syms.items() if ENTRY_SYMBOL.match(n)]
    if len(entries) != 1:
        raise ValueError(f"{elf}: expected one start_unwind_entry symbol, found {len(entries)}")
    return entries[0]


def write_sites(path: Path, addrs: list[int]) -> None:
    path.write_text("".join(f"{a:x}\n" for a in sorted(set(addrs))))


def plugin_for(so: Path, elf: Path, out: Path, sites: Path | None = None,
               compact: bool = False) -> Plugin:
    """Plugin args for `elf`: CUR_TASK_CTXT_PTR and start_unwind_entry resolved from .symtab.

    Symbol values of Thumb functions carry bit 0; the plugin matches instruction addresses.
    """
    syms = symbol_addrs(elf)
    if _CTX_SYMBOL not in syms:
        raise ValueError(f"{elf}: no {_CTX_SYMBOL} symbol")
    args = [f"out={out}", f"entry={unwind_entry(syms, elf) & ~1:x}", f"ctx={syms[_CTX_SYMBOL]:x}"]
    if sites is not None:
        args.append(f"sites={sites}")
    if compact:  # no LOAD/STORE records on disk (campaign point runs)
        args.append("events=compact")
    return Plugin(so, tuple(args))
