"""QEMU replay injector (blueprint 4a): stop at (site, hit k), snapshot, force a panic, resume."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from elftools.elf.elffile import ELFFile

from ppe.inject.layout import FinalState, Snapshot, take_final, take_snapshot, write_final
from ppe.inject.qmp import Qmp
from ppe.inject.rsp import LR, PC, Gdb, Stop
from ppe.qemu import launch
from ppe.qemu.memtrace import (
    EventKind,
    TraceRecord,
    plugin_for,
    read_trace,
    symbol_addrs,
    unwind_entry,
    write_sites,
)
from ppe.schemas.models import Site

BL_SIZE = 4  # Thumb-2 BL/BLX immediate; the scanner only emits those (FACT-SINKS)
BGE_SIZE = 2  # FACT-P01: prologue ends `bge.n .+8; svc 255`
# FACT-EXIT: the F10 exit path is the only `bkpt 0xab` followed by `b .` (0xbeab, 0xe7fe)
EXIT_PATTERN = bytes([0xAB, 0xBE, 0xFE, 0xE7])
BGE_TARGET = 8  # FACT-P01: the taken branch lands 8 bytes after the `bge.n` (past svc + 2 shorts)


class Observer(Protocol):
    """Pass-2 hook (ADR-004): takes over the resume-to-exit step and reads RAM at the horizon."""

    def drive(self, gdb: Gdb, exit_pc: int, horizon_s: float) -> Stop:
        """Resume until the exit breakpoint, handling marker stops; return the exit stop.
        Raises TimeoutError like `Gdb.cont` when the run hangs."""
        ...

    def at_horizon(self, gdb: Gdb) -> None:
        """Called once with the target halted at the exit breakpoint or after a timeout."""
        ...


class PointNotReached(Exception):
    """The program ended before the trigger was hit k times."""


@dataclass(frozen=True)
class Trigger:
    site: Site
    pc: int  # where to stop (even address)
    ret: int | None  # LR to set so the diverted call looks like a `bl` from the site
    resume: int | None  # where execution continues after the trigger, if it is not injected


@dataclass(frozen=True)
class RawRun:
    trigger: Trigger
    k: int
    snapshot: Snapshot
    final: FinalState
    trace: list[TraceRecord]
    timed_out: bool
    returncode: int | None
    cmdline: list[str]
    wall_s: float


def trigger_pc(cls: str, addr: int) -> int:
    return addr - BGE_SIZE if cls == "S2" else addr


def exit_breakpoint(elf: Path) -> int:
    """Address of the semihosting exit `bkpt` (FACT-EXIT), where the final RAM is read."""
    with elf.open("rb") as f:
        text = ELFFile(f).get_section_by_name(".text")
        if text is None:
            raise ValueError(f"{elf}: no .text")
        code: bytes = text.data()
        base: int = text["sh_addr"]
    at = code.find(EXIT_PATTERN)
    if at < 0 or code.find(EXIT_PATTERN, at + 1) >= 0 or at % 2:
        raise ValueError(f"{elf}: expected exactly one aligned exit bkpt")
    return base + at


def trigger_for(site: Site) -> Trigger:
    """S2: stop on the prologue's `bge.n` (executed on every call; the `svc` only on overflow)
    and keep LR, so the panic appears in the caller (FACT-P01). Others: stop on the `bl` to the
    panic helper and set LR as that `bl` would; a `bl` to a panic helper does not return, so only k=1 exists."""
    if site.cls == "S2":
        pc = trigger_pc(site.cls, site.addr)
        return Trigger(site, pc, None, pc + BGE_TARGET)
    return Trigger(site, site.addr, (site.addr + BL_SIZE) | 1, None)


def golden_run(elf: Path, so: Path, pcs: list[int], workdir: Path,
               timeout_s: float, compact: bool = False) -> list[TraceRecord]:
    """Trace of an uninjected run that also logs every execution of each pc in `pcs`. With
    `compact`, no LOAD/STORE records are written (callers that need only SITE, SVC, CTX_STORE,
    UNWIND_ENTRY and ALIAS events)."""
    workdir.mkdir(parents=True, exist_ok=True)
    sites, out = workdir / "golden.sites", workdir / "golden.trace"
    write_sites(sites, pcs)
    res = launch.run(elf, timeout_s, plugin_for(so, elf, out, sites, compact=compact))
    if res.timed_out or res.returncode != 0:
        raise RuntimeError(f"golden run failed (timeout={res.timed_out}, rc={res.returncode})")
    trace = read_trace(out)
    if compact:
        out.unlink()
    return trace


def hits(trace: list[TraceRecord], pc: int) -> list[int]:
    """Instruction counts (counting the instruction itself) of each execution of `pc`."""
    return [r.insn for r in trace if r.kind is EventKind.SITE and r.pc == pc]


def _before(trace: list[TraceRecord], n: int, pc: int) -> list[TraceRecord]:
    return [r for r in trace if r.insn < n and (r.kind is not EventKind.SITE or r.pc == pc)]


def replays_golden(golden: list[TraceRecord], run: RawRun) -> bool:
    """The run is identical to the golden run up to the first stop at the trigger (blueprint
    4a.2). Later stops shift SysTick by a few hundred instructions (FACT-RSP), so nothing after
    the first stop is comparable."""
    first = hits(golden, run.trigger.pc)[0]
    return _before(golden, first, run.trigger.pc) == _before(run.trace, first, run.trigger.pc)


def entry_offset(run: RawRun, n: int) -> int | None:
    """Instruction count of the first start_unwind_entry minus the golden `n`; None if it never
    ran."""
    for r in run.trace:
        if r.kind is EventKind.UNWIND_ENTRY:
            return r.insn - n
    return None


def _wait_for(paths: list[Path], proc: subprocess.Popen[bytes], timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while not all(p.exists() for p in paths):
        if proc.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError("QEMU did not open its debug sockets")
        time.sleep(0.02)


def inject(elf: Path, so: Path, trigger: Trigger, k: int, workdir: Path,
           horizon_s: float, extra_sites: Sequence[int] = (),
           observer: Observer | None = None) -> RawRun:
    """`extra_sites` are also logged as SITE events (marker PCs, both ADR-004 passes);
    `observer` (Pass 2) replaces the final resume and reads RAM at the horizon."""
    workdir.mkdir(parents=True, exist_ok=True)
    sites, out = workdir / "inject.sites", workdir / "inject.trace"
    write_sites(sites, [trigger.pc, *extra_sites])
    plugin = plugin_for(so, elf, out, sites)
    # unix socket paths are limited to ~108 bytes, so they live in a short temp dir
    sockdir = Path(tempfile.mkdtemp(prefix="ppe"))
    debug = launch.Debug(sockdir / "gdb", sockdir / "qmp")
    cmd = launch.build_cmdline(elf, plugin, debug)
    syms = symbol_addrs(elf)
    entry = unwind_entry(syms, elf) | 1  # FACT-P01B; bit 0 selects Thumb in the PC write
    start = time.monotonic()
    timed_out = False
    with (workdir / "qemu.log").open("wb") as log:
        proc = launch.start(cmd, log)
        gdb: Gdb | None = None
        qmp: Qmp | None = None
        try:
            _wait_for([debug.gdb_sock, debug.qmp_sock], proc, 10.0)
            gdb = Gdb.connect(debug.gdb_sock, 10.0)
            qmp = Qmp.connect(debug.qmp_sock, 10.0)
            gdb.set_breakpoint(trigger.pc)
            for hit in range(1, k + 1):
                if gdb.cont(horizon_s).exited:
                    raise PointNotReached(f"{trigger.site.site_id}: only {hit - 1} of {k} hits")
                if (pc := gdb.read_reg(PC)) != trigger.pc:
                    raise RuntimeError(f"stopped at {pc:#x}, expected {trigger.pc:#x}")
                if hit < k:
                    # `c` at a breakpoint re-reports it and single-steps skip the plugin's
                    # callbacks (FACT-RSP), so hop to the next instruction via a second breakpoint.
                    if trigger.resume is None:
                        raise ValueError(f"{trigger.site.site_id} cannot be passed over")
                    gdb.clear_breakpoint(trigger.pc)
                    gdb.set_breakpoint(trigger.resume)
                    if gdb.cont(horizon_s).exited or gdb.read_reg(PC) != trigger.resume:
                        raise RuntimeError(f"did not reach {trigger.resume:#x} after hit {hit}")
                    gdb.clear_breakpoint(trigger.resume)
                    gdb.set_breakpoint(trigger.pc)
            snapshot = take_snapshot(gdb, syms)
            gdb.clear_breakpoint(trigger.pc)
            if trigger.ret is not None:
                gdb.write_reg(LR, trigger.ret)
            gdb.write_reg(PC, entry)
            if gdb.read_reg(PC) != entry & ~1:
                raise RuntimeError("PC write did not take effect")
            exit_pc = exit_breakpoint(elf)
            gdb.set_breakpoint(exit_pc)
            try:
                stop = observer.drive(gdb, exit_pc, horizon_s) if observer else gdb.cont(horizon_s)
            except TimeoutError:
                timed_out = True
                gdb.interrupt(10.0)
                if observer:
                    observer.at_horizon(gdb)
                final = take_final(gdb, syms, at_exit=False)
                qmp.execute("quit")
            else:
                if stop.exited or gdb.read_reg(PC) != exit_pc:
                    raise RuntimeError(f"run ended without stopping at {exit_pc:#x}: {stop}")
                if observer:
                    observer.at_horizon(gdb)
                final = take_final(gdb, syms, at_exit=True)
                gdb.clear_breakpoint(exit_pc)
                gdb.cont(horizon_s)
            proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            for c in (gdb, qmp):
                if c is not None:
                    c.close()
            shutil.rmtree(sockdir)
    write_final(workdir / "final.json", final)
    return RawRun(trigger, k, snapshot, final, read_trace(out), timed_out,
                  None if timed_out else proc.returncode, cmd, time.monotonic() - start)
