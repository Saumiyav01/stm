"""Two-pass deterministic replay (ADR-004, proposal 5.1).

Pass 1 = `inject` with the marker PCs logged as SITE events. Pass 2 = the same injection with
the same marker PCs, stopping by breakpoint on each marker PC (never by Pass-1 icount) and doing
nothing at a stop but reading the watched RAM ranges.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from ppe.inject.qemu_replay import RawRun, Trigger, exit_breakpoint, inject
from ppe.inject.qmp import Qmp
from ppe.inject.rsp import PC, SP, Gdb, Stop
from ppe.oracle.ring import ReadSample, u32
from ppe.oracle.spec import OracleSpec
from ppe.qemu import launch
from ppe.qemu.memtrace import (
    EventKind,
    TraceRecord,
    plugin_for,
    read_trace,
    symbol_addrs,
    write_sites,
)

SVC_LAND = 253  # FACT-P01B: TaskUnwindLand; the last one is t3
THUMB32_PREFIXES = (0b11101, 0b11110, 0b11111)  # ARMv7-M: first halfword bits 15..11 of a 32-bit insn


class MarkerGdb(Protocol):
    """The part of `ppe.inject.rsp.Gdb` the Pass-2 driver uses."""

    def set_breakpoint(self, addr: int) -> None: ...
    def clear_breakpoint(self, addr: int) -> None: ...
    def cont(self, timeout_s: float) -> Stop: ...
    def read_reg(self, n: int) -> int: ...
    def read_mem(self, addr: int, length: int) -> bytes: ...


class MarkerHopFailed(RuntimeError):
    """Stepping over a marker stop did not land on the next instruction (marker not straight-line)."""


@dataclass(frozen=True)
class Marker:
    name: str  # "o1_read_entry", "o1_read_return", "t3", a checkpoint symbol
    pc: int  # even address
    via_svc: bool = False  # located as the SVC 253 instruction rather than a SITE event
    # False = logged by the plugin only. t3 cannot be a stop: after `svc 253` the unwinder does
    # not return to the next instruction, so the hop breakpoint would never fire.
    stop: bool = True


@dataclass(frozen=True)
class MarkerEvent:
    """One Pass-2 marker stop and what was read there."""

    marker: str
    hit: int  # 1-based hit index of this marker
    stop: int  # 0-based index among all marker stops of the run
    read: ReadSample | None = None  # o1_read_return
    ring: bytes | None = None  # checkpoints, horizon


def marker_hits(trace: Sequence[TraceRecord], m: Marker) -> list[int]:
    """Instruction counts of each execution of the marker PC."""
    if m.via_svc:
        return [r.insn for r in trace
                if r.kind is EventKind.SVC and r.pc == m.pc and r.addr == SVC_LAND]
    return [r.insn for r in trace if r.kind is EventKind.SITE and r.pc == m.pc]


def t3_marker(pass1: Sequence[TraceRecord]) -> Marker | None:
    """PC of the last SVC 253 in Pass 1 (t3, FACT-P01B); None if no unwinding happened."""
    pcs = [r.pc for r in pass1 if r.kind is EventKind.SVC and r.addr == SVC_LAND]
    return Marker("t3", pcs[-1], via_svc=True, stop=False) if pcs else None


def spec_markers(spec: OracleSpec, syms: dict[str, int],
                 log_only: Sequence[str] = ()) -> list[Marker]:
    """Symbol markers from .symtab (Thumb bit cleared). A missing symbol is a hard error.
    `log_only` names are logged as SITE events but never stopped at (window brackets)."""
    names = [spec.entry_marker, spec.return_marker, *spec.checkpoint_markers]
    missing = [n for n in [*names, *log_only] if n not in syms]
    if missing:
        raise ValueError(f"marker symbols not in ELF: {missing}")
    return [*(Marker(n, syms[n] & ~1) for n in names),
            *(Marker(n, syms[n] & ~1, stop=False) for n in log_only)]


def insn_size(first_halfword: int) -> int:
    return 4 if first_halfword >> 11 in THUMB32_PREFIXES else 2


@dataclass
class Pass2Observer:
    """`Observer` for `inject`: PC breakpoints on the markers, memory reads only (ADR-004)."""

    spec: OracleSpec
    markers: list[Marker]
    ring_addr: int
    events: list[MarkerEvent] = field(default_factory=list)
    horizon_ring: bytes | None = None
    _hits: dict[str, int] = field(default_factory=dict)
    _armed: set[int] = field(default_factory=set)
    # hop target -> marker pc: hops whose next-instruction breakpoint has not been reached yet
    # because another task stopped first (a context switch inside the hop)
    _pending: dict[int, int] = field(default_factory=dict)

    def _read(self, gdb: MarkerGdb, m: Marker) -> tuple[ReadSample | None, bytes | None]:
        if m.name == self.spec.return_marker:
            buf = gdb.read_mem(gdb.read_reg(SP) + self.spec.copyout_sp_off, self.spec.rec_size)
            head = u32(gdb.read_mem(self.ring_addr + self.spec.head_off, 4), 0)
            tail = u32(gdb.read_mem(self.ring_addr + self.spec.tail_off, 4), 0)
            return ReadSample(buf, head, tail), None
        if m.name in self.spec.checkpoint_markers:
            return None, gdb.read_mem(self.ring_addr, self.spec.ring_len)
        return None, None

    def arm(self, gdb: MarkerGdb) -> None:
        """Breakpoints on every stop marker. Idempotent: a campaign point arms before the injection
        so that the marker schedule covers the whole run (stop-matched control, 5.1)."""
        for m in self.markers:
            if m.stop and m.pc not in self._armed:
                gdb.set_breakpoint(m.pc)
                self._armed.add(m.pc)

    def is_marker(self, pc: int) -> bool:
        return any(m.stop and m.pc == pc for m in self.markers)

    @property
    def pending_hops(self) -> frozenset[int]:
        return frozenset(self._pending)

    def service(self, gdb: MarkerGdb, pc: int) -> None:
        """Handle the stop at marker `pc`: read the watched ranges and start the hop past the
        breakpoint. The hop ends at the stop on the next instruction (`handle`); other stops,
        of another task after a context switch, may come first and are handled by the caller."""
        m = next(x for x in self.markers if x.stop and x.pc == pc)
        n = self._hits[m.name] = self._hits.get(m.name, 0) + 1
        read, ring = self._read(gdb, m)
        self.events.append(MarkerEvent(m.name, n, len(self.events), read, ring))
        # FACT-RSP: `c` at a breakpoint re-reports it, `s` skips plugin callbacks; hop with
        # a second breakpoint on the next instruction instead.
        nxt = pc + insn_size(int.from_bytes(gdb.read_mem(pc, 2), "little"))
        if nxt in self._armed or nxt in self._pending:
            raise MarkerHopFailed(f"{m.name} at {pc:#x}: hop target {nxt:#x} is a breakpoint")
        gdb.clear_breakpoint(pc)
        gdb.set_breakpoint(nxt)
        self._pending[nxt] = pc

    def handle(self, gdb: MarkerGdb, pc: int) -> bool:
        """A stop at a marker (serviced) or at a pending hop target (hop completed: the marker
        breakpoint is restored). False for any other stop."""
        if pc in self._pending:
            gdb.clear_breakpoint(pc)
            gdb.set_breakpoint(self._pending.pop(pc))
            return True
        if self.is_marker(pc):
            self.service(gdb, pc)
            return True
        return False

    def _hops_done(self) -> None:
        if self._pending:
            raise MarkerHopFailed("run ended with hops not completed: " + ", ".join(
                f"{m:#x} -> {h:#x}" for h, m in sorted(self._pending.items())))

    def drive(self, gdb: MarkerGdb, exit_pc: int, horizon_s: float,
              reached: Callable[[], bool] | None = None, poll_s: float = 1.0) -> Stop:
        """Run to `exit_pc`, servicing marker stops. TimeoutError when the guest horizon is
        `reached()` (ADR-005) or, without `reached`, after `horizon_s` wall seconds."""
        self.arm(gdb)
        while True:
            stop = gdb.cont(horizon_s) if reached is None else _wait(gdb, reached, poll_s, horizon_s)
            if stop.exited:
                self._hops_done()
                return stop
            pc = gdb.read_reg(PC)
            if pc == exit_pc:
                self._hops_done()
                return stop
            if not self.handle(gdb, pc):
                raise RuntimeError(f"stopped at unexpected pc {pc:#x}")

    def at_horizon(self, gdb: MarkerGdb) -> None:
        self.horizon_ring = gdb.read_mem(self.ring_addr, self.spec.ring_len)


@runtime_checkable
class _Waitable(MarkerGdb, Protocol):
    def resume(self) -> None: ...
    def wait_stop(self, timeout_s: float) -> Stop: ...


class WallGuard(Exception):
    """The wall-clock crash guard fired before the guest-time horizon: a harness failure, never
    a verdict (ADR-005)."""


def _wait(gdb: MarkerGdb, reached: Callable[[], bool], poll_s: float, guard_s: float) -> Stop:
    """Resume and wait for the next stop, polling `reached` every `poll_s` wall seconds.
    TimeoutError once the guest horizon is reached; WallGuard after `guard_s` without it."""
    if not isinstance(gdb, _Waitable):
        raise TypeError("a guest-time horizon needs resume/wait_stop")
    start = time.monotonic()
    gdb.resume()
    while True:
        try:
            return gdb.wait_stop(poll_s)
        except TimeoutError:
            if reached():
                raise
            if time.monotonic() - start > guard_s:
                raise WallGuard(f"no stop and guest horizon not reached after {guard_s} s") from None


@dataclass(frozen=True)
class MarkerPass:
    """One QEMU run without an injection: the Pass-1 (no stops) or Pass-2 (stops) of a
    calibration cell, or a golden run."""

    trace: list[TraceRecord]
    events: list[MarkerEvent]
    horizon_ring: bytes | None
    timed_out: bool
    returncode: int | None
    wall_s: float


def _wait_for_sockets(paths: list[Path], proc: subprocess.Popen[bytes], timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while not all(p.exists() for p in paths):
        if proc.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError("QEMU did not open its debug sockets")
        time.sleep(0.02)


def run_marker_pass(elf: Path, so: Path, extra_sites: Sequence[int], observer: Pass2Observer,
                    workdir: Path, horizon_s: float) -> MarkerPass:
    """Run `elf` to its exit breakpoint (FACT-EXIT) with `observer` handling marker stops (none
    when it has no stop markers), reading the horizon ring there. No injection."""
    workdir.mkdir(parents=True, exist_ok=True)
    sites, out = workdir / "run.sites", workdir / "run.trace"
    write_sites(sites, list(extra_sites))
    plugin = plugin_for(so, elf, out, sites)
    sockdir = Path(tempfile.mkdtemp(prefix="ppe"))
    debug = launch.Debug(sockdir / "gdb", sockdir / "qmp")
    cmd = launch.build_cmdline(elf, plugin, debug)
    exit_pc = exit_breakpoint(elf)
    start = time.monotonic()
    timed_out = False
    with (workdir / "qemu.log").open("wb") as log:
        proc = launch.start(cmd, log)
        gdb: Gdb | None = None
        qmp: Qmp | None = None
        try:
            _wait_for_sockets([debug.gdb_sock, debug.qmp_sock], proc, 10.0)
            gdb = Gdb.connect(debug.gdb_sock, 10.0)
            qmp = Qmp.connect(debug.qmp_sock, 10.0)
            gdb.set_breakpoint(exit_pc)
            try:
                stop = observer.drive(gdb, exit_pc, horizon_s)
            except TimeoutError:
                timed_out = True
                gdb.interrupt(10.0)
                observer.at_horizon(gdb)
                qmp.execute("quit")
            else:
                if stop.exited or gdb.read_reg(PC) != exit_pc:
                    raise RuntimeError(f"run ended without stopping at {exit_pc:#x}: {stop}")
                observer.at_horizon(gdb)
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
    return MarkerPass(read_trace(out), observer.events, observer.horizon_ring, timed_out,
                      None if timed_out else proc.returncode, time.monotonic() - start)


@dataclass(frozen=True)
class TwoPassRun:
    pass1: RawRun
    pass2: RawRun
    markers: list[Marker]  # as used in both passes (t3 included when Pass 1 unwound)
    events: list[MarkerEvent]
    horizon_ring: bytes | None


def run_two_pass(elf: Path, so: Path, trigger: Trigger, k: int, workdir: Path,
                 horizon_s: float, spec: OracleSpec) -> TwoPassRun:
    """Pass 1 (marker PCs logged) then Pass 2 (same injection, marker stops, reads)."""
    syms = symbol_addrs(elf)
    if spec.o1_symbol not in syms:
        raise ValueError(f"{elf}: no {spec.o1_symbol} symbol")
    symbol_markers = spec_markers(spec, syms)
    pass1 = inject(elf, so, trigger, k, workdir / "pass1", horizon_s,
                   extra_sites=[m.pc for m in symbol_markers])
    t3 = t3_marker(pass1.trace)
    markers = [*symbol_markers, *([t3] if t3 else [])]
    obs = Pass2Observer(spec, markers, syms[spec.o1_symbol] + spec.ring_off)
    # t3 is a stop-only marker; its PC is also in the logged SVC events of both passes
    pass2 = inject(elf, so, trigger, k, workdir / "pass2", horizon_s,
                   extra_sites=[m.pc for m in symbol_markers], observer=obs)
    return TwoPassRun(pass1, pass2, markers, obs.events, obs.horizon_ring)


__all__ = [
    "Marker",
    "MarkerEvent",
    "MarkerGdb",
    "MarkerHopFailed",
    "MarkerPass",
    "Pass2Observer",
    "TwoPassRun",
    "insn_size",
    "marker_hits",
    "run_marker_pass",
    "run_two_pass",
    "spec_markers",
    "t3_marker",
]
