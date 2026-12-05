"""One injection point of the Rev 8 campaign (proposal 3.1, 6.2, 8): stop at the k-th execution of
`dec(s)`, snapshot the raw state vector sigma, then either divert (the class rule of 6.2) or not
(the stop-matched control), and run to the exit with an ADR-004 observer.

Hits 1..k-1 are passed with a hop breakpoint on every successor of `dec` (`c` at a breakpoint
re-reports it and `s` skips plugin callbacks, FACT-RSP), so the stop schedule of an injected run
and of its stop-matched control are identical.
"""
from __future__ import annotations

import shutil
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ppe.inject.equiv import Tools, _block_start
from ppe.inject.layout import (
    ARC_HEADER,
    CTXT_SYMBOL,
    MUTEX_OWNER_PTR,
    TASK_FROM_CTXT,
    TASK_SIZE,
    decode_task,
)
from ppe.inject.qemu_replay import BL_SIZE
from ppe.inject.qmp import Qmp
from ppe.inject.rsp import LR, PC, Gdb
from ppe.oracle.replay import MarkerHopFailed, Pass2Observer, _wait_for_sockets
from ppe.qemu import launch
from ppe.qemu.memtrace import (
    SRAM,
    TraceRecord,
    last_insn,
    plugin_for,
    read_trace_events,
    write_sites,
)
from ppe.scanner.cfg import Binary, Insn
from ppe.scanner.inventory import SiteRec

TLS_ADDR = 0x2000_0000  # FACT-TLS
TLS_PENDING = TLS_ADDR + 8  # FACT-TLS: unwind_pending
Mode = Literal["inject", "control"]
MAX_FRAMES = 12


class PointNotReached(Exception):
    """The program ended before `dec` was executed k times."""


class NotVictim(Exception):
    """The k-th execution of `dec` is not task-level code of the planned victim (the census came
    from an unstopped golden trace, so the stop checks what it found)."""


@dataclass(frozen=True)
class Sigma:
    """Raw state vector at the stop (proposal 3.3). Every field has a name and an address; a field
    the harness cannot read (no verified location) is simply absent, never guessed."""

    victim_prio: int  # intrinsic priority of the current task (FACT-OFF)
    victim_inherited: int | None
    victim_state: int
    victim_unwinding: bool
    o1_owner: str  # "free" | "victim" | "other" (GenericMutex.owner @+4, FACT-OFF)
    nested_drop_cnt: int  # TLS +4 (FACT-TLS)
    unwind_pending: int  # TLS +8 (FACT-TLS)
    ring_head: int  # O1 counters (proposal 4.1)
    ring_tail: int
    frames: tuple[int, ...]  # return addresses, innermost first (r7 chain)
    thread: bool  # IPSR == 0 (FACT-XPSR)


@dataclass(frozen=True)
class PointRun:
    trace: list[TraceRecord]
    sigma: Sigma
    horizon_ring: bytes | None
    o1_owner_word: int  # at the end of the run
    timed_out: bool
    returncode: int | None
    qemu_log: str
    wall_s: float


def successors(b: Binary, dec: int) -> list[int]:
    """Addresses execution can reach right after `dec` (one of them is hit when it retires)."""
    i: Insn = b.insns[dec]
    nxt = dec + i.size
    if i.kind == "jump_cond" and i.target is not None:
        return sorted({i.target, nxt})
    if i.kind == "tbl":
        return sorted(set(i.table))
    return [nxt]  # `it` and plain instructions fall through


def frame_chain(gdb: Gdb, pc: int, in_prologue: bool, text: tuple[int, int]) -> tuple[int, ...]:
    """Return addresses innermost first. Rust/Hopter frames keep r7 = address of the saved
    (r7, lr) pair (`push {.., r7, lr}; add r7, sp, #N`, see pilot/V2p_facts.txt). In a prologue
    `dec` the frame is not yet built: LR is the return address and r7 is the caller's."""
    out = [pc]
    fp = gdb.read_reg(7)
    if in_prologue:
        out.append(gdb.read_reg(LR) & ~1)
    while len(out) < MAX_FRAMES and fp in SRAM and fp % 4 == 0:  # FACT-MEM
        saved, ret = (int.from_bytes(gdb.read_mem(fp + o, 4), "little") for o in (0, 4))
        ret &= ~1
        if not text[0] <= ret < text[1] or (saved != 0 and saved <= fp):
            break
        out.append(ret)
        fp = saved
    return tuple(out)


def _word(gdb: Gdb, addr: int) -> int:
    return int.from_bytes(gdb.read_mem(addr, 4), "little")


def read_sigma(gdb: Gdb, t: Tools, o1: int, ring: int, site: SiteRec, text: tuple[int, int]) -> Sigma:
    task_addr = _word(gdb, t.syms[CTXT_SYMBOL]) - TASK_FROM_CTXT  # FACT-OFF
    task = decode_task(gdb.read_mem(task_addr, TASK_SIZE))
    owner = _word(gdb, o1 + MUTEX_OWNER_PTR)  # FACT-O1OWN
    who = "free" if owner == 0 else ("victim" if owner + ARC_HEADER == task_addr else "other")
    pc = gdb.read_reg(PC) & ~1
    return Sigma(task.intrinsic_priority, task.inherited_priority, task.state, task.is_unwinding,
                 who, _word(gdb, TLS_ADDR + 4), _word(gdb, TLS_PENDING), _word(gdb, ring),
                 _word(gdb, ring + 4), frame_chain(gdb, pc, site.cls in ("P", "Pd"), text),
                 gdb.read_reg(XPSR) & IPSR_MASK == 0)


def divert(gdb: Gdb, t: Tools, b: Binary, s: SiteRec) -> None:
    """The per-class injection rules of proposal 6.2 (validated by gate V2' on `call`/`svc` sites)."""
    if s.cls == "P":
        gdb.write_reg(PC, t.entry | 1)
    elif s.cls == "Pd":
        gdb.write_mem(TLS_PENDING, (1).to_bytes(4, "little"))
    elif s.cls == "X":
        if s.via in ("call", "pred-call", "indirect-call"):
            gdb.write_reg(LR, (s.addr + BL_SIZE) | 1)
        gdb.write_reg(PC, t.entry | 1)  # a tail call keeps the caller's LR
    else:  # E: the sink block, operands as they are at dec (V2' set the natural ones)
        gdb.write_reg(PC, _block_start(b, s) | 1)


IO_ROOTS = (Path("/dev/shm/ppe_io"), Path("scratch/ppe_io"))


def io_root() -> Path:
    """Where a run's trace, sites file and sockets live: tmpfs if writable, else scratch/."""
    for root in IO_ROOTS:
        try:
            root.mkdir(parents=True, exist_ok=True)
            probe = Path(tempfile.mkdtemp(prefix="probe", dir=root))
            probe.rmdir()
        except OSError:
            continue
        return root
    raise OSError(f"no writable I/O directory among {IO_ROOTS}")


def _no_clash(observer: Pass2Observer, dec: int, hop: Sequence[int]) -> None:
    """A pending marker hop must not share an address with the site or its hop breakpoints."""
    clash = observer.pending_hops & {dec, *hop}
    if clash:
        raise MarkerHopFailed(f"marker hop target {sorted(clash)} is a site breakpoint")


def run_point(t: Tools, b: Binary, s: SiteRec, k: int, victim_prio: int, mode: Mode,
              observer: Pass2Observer, o1: int, extra_sites: Sequence[int], workdir: Path,
              horizon_s: float, horizon_insn: int) -> PointRun:
    """One run. Its trace, sites file and sockets go to a fresh directory under `io_root()`,
    removed when the run ends, whatever the outcome; only qemu.log stays in `workdir`."""
    io = Path(tempfile.mkdtemp(prefix="pt", dir=io_root()))
    try:
        return _run_point(t, b, s, k, victim_prio, mode, observer, o1, extra_sites, workdir,
                          horizon_s, horizon_insn, io)
    finally:
        shutil.rmtree(io, ignore_errors=True)


def _run_point(t: Tools, b: Binary, s: SiteRec, k: int, victim_prio: int, mode: Mode,
               observer: Pass2Observer, o1: int, extra_sites: Sequence[int], workdir: Path,
               horizon_s: float, horizon_insn: int, io: Path) -> PointRun:
    """`horizon_insn`: guest-time horizon (ADR-005). A run that has not exited is ended once its
    trace shows that many instructions; `horizon_s` is only the wall-clock crash guard."""
    if s.dec is None:
        raise ValueError(f"{s.func}: site has no decision instruction")
    workdir.mkdir(parents=True, exist_ok=True)
    sites, out = io / "point.sites", io / "point.trace"
    write_sites(sites, [s.dec, s.addr, *extra_sites])
    plugin = plugin_for(t.so, t.elf, out, sites, compact=True)
    debug = launch.Debug(io / "gdb", io / "qmp")
    text = (min(lo for lo, _ in b.ranges), max(hi for _, hi in b.ranges))
    hop = successors(b, s.dec)
    start = time.monotonic()
    timed_out = False
    sigma: Sigma | None = None
    owner_end = 0
    with (workdir / "qemu.log").open("wb") as log:
        proc = launch.start(launch.build_cmdline(t.elf, plugin, debug), log)
        gdb: Gdb | None = None
        qmp: Qmp | None = None
        try:
            _wait_for_sockets([debug.gdb_sock, debug.qmp_sock], proc, 10.0)
            gdb = Gdb.connect(debug.gdb_sock, 10.0)
            qmp = Qmp.connect(debug.qmp_sock, 10.0)
            observer.arm(gdb)  # the marker schedule covers the whole run, before the point too
            gdb.set_breakpoint(s.dec)
            n = 0
            while n < k:
                if gdb.cont(horizon_s).exited:
                    raise PointNotReached(f"{s.func}+{s.offset}: {n} of {k} hits")
                pc = gdb.read_reg(PC) & ~1
                if observer.handle(gdb, pc):
                    _no_clash(observer, s.dec, hop)
                    continue
                if pc != s.dec:
                    raise RuntimeError(f"stopped at {pc:#x}, expected {s.dec:#x}")
                n += 1
                if n < k:
                    gdb.clear_breakpoint(s.dec)
                    for h in hop:
                        gdb.set_breakpoint(h)
                    while True:
                        if gdb.cont(horizon_s).exited:
                            raise RuntimeError(f"program ended inside hit {n} of {s.dec:#x}")
                        at = gdb.read_reg(PC) & ~1
                        if at in hop:
                            break
                        if not observer.handle(gdb, at):
                            raise RuntimeError(f"stopped at {at:#x} leaving {s.dec:#x}")
                        _no_clash(observer, s.dec, hop)
                    for h in hop:
                        gdb.clear_breakpoint(h)
                    gdb.set_breakpoint(s.dec)
            ring = o1 + observer.spec.ring_off
            sigma = read_sigma(gdb, t, o1, ring, s, text)
            if not sigma.thread or sigma.victim_prio != victim_prio:
                raise NotVictim(f"{s.func}+{s.offset} hit {k}: prio {sigma.victim_prio}, thread {sigma.thread}")
            gdb.clear_breakpoint(s.dec)
            if mode == "inject":
                divert(gdb, t, b, s)
            gdb.set_breakpoint(t.exit_pc)
            try:
                stop = observer.drive(gdb, t.exit_pc, horizon_s,
                                      lambda: (last_insn(out) or 0) >= horizon_insn)
            except TimeoutError:
                timed_out = True
                gdb.interrupt(10.0)
                observer.at_horizon(gdb)
                owner_end = _word(gdb, o1 + MUTEX_OWNER_PTR)  # FACT-O1OWN
                qmp.execute("quit")
            else:
                if stop.exited or (gdb.read_reg(PC) & ~1) != t.exit_pc:
                    raise RuntimeError(f"run ended without stopping at {t.exit_pc:#x}: {stop}")
                observer.at_horizon(gdb)
                owner_end = _word(gdb, o1 + MUTEX_OWNER_PTR)  # FACT-O1OWN
                gdb.clear_breakpoint(t.exit_pc)
                gdb.cont(horizon_s)
            proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            for c in (gdb, qmp):
                if c is not None:
                    c.close()
    if sigma is None:
        raise RuntimeError("no sigma")
    # LOAD/STORE records are not used by any verdict here (bit-band ALIAS, SITE, SVC, CTX_STORE and
    # UNWIND_ENTRY are), and a hung run logs millions of them
    events = read_trace_events(out)  # the caller removes `io` right after
    return PointRun(events, sigma, observer.horizon_ring, owner_end, timed_out,
                    None if timed_out else proc.returncode,
                    (workdir / "qemu.log").read_text(errors="replace"), time.monotonic() - start)


XPSR = 25  # FACT-XPSR: gdb register number of xpsr on QEMU's M-profile stub
IPSR_MASK = 0x1FF  # ARMv7-M: IPSR = xpsr[8:0], 0 in thread mode
