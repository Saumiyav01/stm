"""Instruction-level CFG of a Thumb-2 ELF (proposal 3.4, Lemma 1 setting).

Decoding follows the `$t`/`$d` mapping symbols (FACT-MAPSYM): the two `.short` words after each
prologue `svc` (FACT-P01) are data and are never decoded. A function is a sized FUNC symbol.

Control transfers:
- a conditional branch (`b<cc>`, `cbz`, `cbnz`) selects between its taken and fall-through edge;
- an instruction predicated by an `it` block that writes the PC (`popls {pc}`, `bxne lr`,
  `bne`) is a conditional exit whose deciding instruction is the `it` (Lemma 1, caveat 3);
- `tbb`/`tbh` are resolved statically from the table that follows them;
- `bx rN`, `mov pc, rN`, `ldr pc, ..` and `blx rN` are indirect (caveat 1): they are listed, and
  their targets come from golden traces (`ppe.scanner.indirect`), never from guessing.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from capstone import (
    CS_ARCH_ARM,
    CS_GRP_CALL,
    CS_GRP_JUMP,
    CS_MODE_MCLASS,
    CS_MODE_THUMB,
    CS_OP_IMM,
    CS_OP_REG,
    Cs,
    CsInsn,
)
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

Kind = Literal["plain", "call", "call_ind", "jump", "jump_cond", "jump_ind", "ret", "it", "svc",
               "trap", "tbl"]
CC_AL = 15  # capstone ARM_CC_AL: not predicated
EdgeKind = Literal["fall", "uncond", "taken", "not-taken", "case"]
SVC_PROLOGUES = (254, 255)  # FACT-P01 (255), FACT-SVC254 (254)
PROLOGUE_TRAILER = 4  # FACT-P01: two `.short` words follow the prologue svc
_IT_LETTERS = "te"


@dataclass(frozen=True)
class Insn:
    addr: int
    size: int
    mnemonic: str
    op_str: str
    kind: Kind
    target: int | None  # direct branch/call target, `svc` number for kind "svc"
    it_addr: int | None  # the `it` instruction that predicates this one, if any
    it_runs_if_true: bool  # inside an IT block: does this slot run when the `it` condition holds
    table: tuple[int, ...] = ()  # tbb/tbh: resolved case targets


@dataclass(frozen=True)
class Func:
    name: str  # mangled symbol
    lo: int
    hi: int


@dataclass(frozen=True)
class Edge:
    src: int  # block index
    dst: int
    kind: EdgeKind
    dec: int | None  # address of the instruction whose outcome selects this edge
    dec_kind: str  # "bcond", "cbz", "it", "tbb", "" when unconditional


@dataclass(frozen=True)
class Block:
    start: int
    insns: tuple[Insn, ...]


@dataclass(frozen=True)
class FuncCfg:
    func: Func
    blocks: tuple[Block, ...]
    edges: tuple[Edge, ...]

    def in_edges(self, b: int) -> list[Edge]:
        return [e for e in self.edges if e.dst == b]


@dataclass(frozen=True)
class Binary:
    path: Path
    funcs: tuple[Func, ...]
    insns: dict[int, Insn]  # address -> instruction, `$t` ranges only
    ranges: tuple[tuple[int, int], ...]  # `$t` ranges as (lo, hi)

    def func_at(self, addr: int) -> Func | None:
        starts = [f.lo for f in self.funcs]
        i = bisect_right(starts, addr) - 1
        if i >= 0 and self.funcs[i].lo <= addr < self.funcs[i].hi:
            return self.funcs[i]
        return None

    def function_insns(self, f: Func) -> list[Insn]:
        return [self.insns[a] for a in sorted(self.insns) if f.lo <= a < f.hi]


def _it_slots(mnemonic: str) -> int:
    """Instructions an `it`-family mnemonic predicates ('it' -> 1, 'itte' -> 3)."""
    return len(mnemonic) - 1 if set(mnemonic[2:]) <= set(_IT_LETTERS) else 0


def _writes_pc(md: Cs, i: CsInsn) -> bool:
    ops = i.operands
    return bool(ops) and ops[0].type == CS_OP_REG and md.reg_name(ops[0].reg) == "pc"


def _classify(md: Cs, code: bytes, addr: int, in_it: tuple[int, bool] | None,
              data: dict[int, bytes]) -> Insn | None:
    insns = list(md.disasm(code, addr, count=1))
    if not insns:
        return None
    i = insns[0]
    m: str = i.mnemonic
    ops = i.operands
    imm = int(ops[0].imm) if ops and ops[0].type == CS_OP_IMM else None
    base = m.split(".")[0]
    it_addr, runs = in_it if in_it is not None else (None, True)
    kind: Kind = "plain"
    target: int | None = None
    table: tuple[int, ...] = ()
    if _it_slots(m) and m.startswith("it"):
        kind = "it"
    elif base == "svc" and imm is not None:
        kind, target = "svc", imm
    elif base in ("udf", "trap"):
        kind = "trap"
    elif base in ("tbb", "tbh"):
        kind = "tbl"
        size = 1 if base == "tbb" else 2
        tbl = data.get(addr + int(i.size), b"")
        table = tuple(addr + 4 + 2 * int.from_bytes(tbl[k:k + size], "little")
                      for k in range(0, len(tbl) - size + 1, size))
    elif i.group(CS_GRP_CALL):
        kind, target = ("call", imm) if imm is not None else ("call_ind", None)
    elif base in ("cbz", "cbnz"):
        kind, target = "jump_cond", int(ops[-1].imm)
    elif i.group(CS_GRP_JUMP) and imm is not None:
        kind, target = ("jump" if (i.cc == CC_AL or it_addr is not None) else "jump_cond"), imm
    elif base.startswith("bx"):
        kind = "ret" if i.op_str.strip() == "lr" else "jump_ind"
    elif base in ("pop", "ldm", "ldmia") and "pc" in i.op_str:
        kind = "ret"
    elif base in ("mov", "ldr", "add") and _writes_pc(md, i):
        kind = "ret" if ("lr" in i.op_str or "[sp" in i.op_str) else "jump_ind"
    return Insn(addr, int(i.size), m, i.op_str, kind, target, it_addr, runs, table)


def load_binary(elf_path: Path) -> Binary:
    """Decode every `$t` range of `.text`; the table bytes after `tbb`/`tbh` come from `$d`."""
    with elf_path.open("rb") as f:
        elf = ELFFile(f)
        text = elf.get_section_by_name(".text")
        symtab = elf.get_section_by_name(".symtab")
        if text is None or not isinstance(symtab, SymbolTableSection):
            raise ValueError(f"{elf_path}: missing .text or .symtab")
        base: int = text["sh_addr"]
        code: bytes = text.data()
        modes: list[tuple[int, str]] = []
        funcs: list[Func] = []
        for s in symtab.iter_symbols():
            name: str = s.name
            if name.startswith(("$t", "$d")):
                modes.append((int(s["st_value"]), name[1]))
            elif s["st_info"]["type"] == "STT_FUNC" and s["st_size"] > 0:
                lo = int(s["st_value"]) & ~1
                funcs.append(Func(name, lo, lo + int(s["st_size"])))
    modes.sort()
    end = base + len(code)
    ranges: list[tuple[int, int]] = []
    data: dict[int, bytes] = {}
    for k, (start, kind) in enumerate(modes):
        stop = min(modes[k + 1][0] if k + 1 < len(modes) else end, end)
        if start < base or start >= end:
            continue
        if kind == "t":
            ranges.append((start, stop))
        else:
            data[start] = code[start - base:stop - base]
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.detail = True
    insns: dict[int, Insn] = {}
    for lo, hi in ranges:
        pc = lo
        left = 0  # instructions still predicated by the last `it`
        pattern, it_at, slot = "", 0, 0
        while pc < hi:
            state = (it_at, pattern[slot] == "t") if left > 0 else None
            insn = _classify(md, code[pc - base:pc - base + 4], pc, state, data)
            if insn is None:
                pc += 2
                continue
            insns[pc] = insn
            if left > 0:
                left, slot = left - 1, slot + 1
            if insn.kind == "it":
                left, slot, it_at = _it_slots(insn.mnemonic), 0, pc
                pattern = "t" + insn.mnemonic[2:]
            pc += insn.size + (PROLOGUE_TRAILER if insn.kind == "svc" and insn.target in SVC_PROLOGUES else 0)
    return Binary(elf_path, tuple(sorted(funcs, key=lambda f: f.lo)), insns, tuple(ranges))


def _ends_block(i: Insn) -> bool:
    return i.kind in ("jump", "jump_cond", "jump_ind", "ret", "svc", "trap", "tbl")


def build_cfg(b: Binary, f: Func) -> FuncCfg:
    insns = b.function_insns(f)
    if not insns:
        return FuncCfg(f, (), ())
    addr_set = {i.addr for i in insns}
    leaders = {insns[0].addr}
    for k, i in enumerate(insns):
        if i.target is not None and i.kind in ("jump", "jump_cond") and f.lo <= i.target < f.hi:
            leaders.add(i.target)
        for t in i.table:
            if t in addr_set:
                leaders.add(t)
        if _ends_block(i) and k + 1 < len(insns):
            leaders.add(insns[k + 1].addr)
    blocks: list[Block] = []
    cur: list[Insn] = []
    for k, i in enumerate(insns):
        if i.addr in leaders and cur:
            blocks.append(Block(cur[0].addr, tuple(cur)))
            cur = []
        cur.append(i)
        contiguous = k + 1 < len(insns) and insns[k + 1].addr == i.addr + i.size
        if _ends_block(i) and (contiguous or k + 1 == len(insns)) or not contiguous and cur:
            blocks.append(Block(cur[0].addr, tuple(cur)))
            cur = []
    if cur:
        blocks.append(Block(cur[0].addr, tuple(cur)))
    index = {bl.start: n for n, bl in enumerate(blocks)}
    edges: list[Edge] = []
    for n, bl in enumerate(blocks):
        last = bl.insns[-1]
        nxt = last.addr + last.size
        fall = index.get(nxt)
        predicated = last.it_addr is not None and last.kind in ("jump", "ret", "jump_ind")
        if last.kind == "jump_cond" and last.target is not None:
            if last.target in index:
                kind = "cbz" if last.mnemonic.startswith("cb") else "bcond"
                edges.append(Edge(n, index[last.target], "taken", last.addr, kind))
            if fall is not None:
                edges.append(Edge(n, fall, "not-taken", last.addr,
                                  "cbz" if last.mnemonic.startswith("cb") else "bcond"))
        elif predicated and last.it_addr is not None:
            if last.kind == "jump" and last.target in index:
                edges.append(Edge(n, index[last.target], "taken", last.it_addr, "it"))
            if fall is not None:
                edges.append(Edge(n, fall, "not-taken", last.it_addr, "it"))
        elif last.kind == "jump" and last.target is not None:
            if last.target in index:
                edges.append(Edge(n, index[last.target], "uncond", None, ""))
        elif last.kind == "tbl":
            for t in sorted(set(last.table)):
                if t in index:
                    edges.append(Edge(n, index[t], "case", last.addr, "tbb"))
        elif not _ends_block(last) and fall is not None:
            edges.append(Edge(n, fall, "fall", None, ""))
    return FuncCfg(f, tuple(blocks), tuple(edges))
