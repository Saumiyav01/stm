"""A marker hop interrupted by another task's breakpoint completes later (context switch)."""
from __future__ import annotations

import pytest

from ppe.inject.rsp import PC, SP, Stop
from ppe.oracle.replay import Marker, MarkerHopFailed, Pass2Observer
from ppe.oracle.spec import OracleSpec

SPEC = OracleSpec(o1_symbol="O1", ring_off=0, head_off=0, tail_off=4, slots_off=8, n_slots=16,
                  rec_size=24, seq_off=0, crc_off=20, copyout_sp_off=0x10,
                  entry_marker="o1_read_entry", return_marker="o1_read_return",
                  checkpoint_markers=("o1_ckpt",))
CKPT = Marker("o1_ckpt", 0x100)  # 16-bit instruction: hop target 0x102
OTHER, EXIT = 0x500, 0x200  # a breakpoint of the other task, the exit breakpoint


class FakeGdb:
    """Runs a fixed pc sequence; `c` at a breakpoint re-reports it (FACT-RSP)."""

    def __init__(self, program: list[int]) -> None:
        self.program, self.i, self.cur = program, 0, program[0]
        self.bps: set[int] = set()
        self.mem = bytearray(0x1000)
        self.mem[0x100:0x102] = (0xBF00).to_bytes(2, "little")

    def set_breakpoint(self, addr: int) -> None:
        self.bps.add(addr)

    def clear_breakpoint(self, addr: int) -> None:
        self.bps.discard(addr)

    def cont(self, timeout_s: float) -> Stop:
        if self.cur in self.bps:
            return Stop(False, "T05")
        while self.i + 1 < len(self.program):
            self.i += 1
            self.cur = self.program[self.i]
            if self.cur in self.bps:
                return Stop(False, "T05")
        return Stop(True, "W00")

    def read_reg(self, n: int) -> int:
        return {PC: self.cur, SP: 0x800}[n]

    def read_mem(self, addr: int, length: int) -> bytes:
        return bytes(self.mem[addr:addr + length])


def run_to(gdb: FakeGdb, obs: Pass2Observer, stop_at: int) -> None:
    """The caller's loop of `run_point` before the injection: handle marker and hop stops."""
    while True:
        assert not gdb.cont(1.0).exited
        if gdb.cur == stop_at:
            return
        assert obs.handle(gdb, gdb.cur)


def test_hop_interrupted_by_another_task_completes_later() -> None:
    # C stops at o1_ckpt, sleeps; S runs to its breakpoint; C resumes at the next instruction
    gdb = FakeGdb([0x0F0, 0x100, 0x400, OTHER, 0x402, 0x102, 0x104, 0x100, 0x102, EXIT])
    obs = Pass2Observer(SPEC, [CKPT], 0x400)
    obs.arm(gdb)
    gdb.set_breakpoint(OTHER)
    run_to(gdb, obs, OTHER)
    assert obs.pending_hops == {0x102} and 0x100 not in gdb.bps
    gdb.clear_breakpoint(OTHER)
    gdb.set_breakpoint(EXIT)
    stop = obs.drive(gdb, EXIT, 1.0)
    assert not stop.exited and gdb.cur == EXIT
    assert [(e.marker, e.hit) for e in obs.events] == [("o1_ckpt", 1), ("o1_ckpt", 2)]
    assert gdb.bps == {0x100, EXIT} and not obs.pending_hops


def test_hop_never_reached_fails_at_the_exit() -> None:
    gdb = FakeGdb([0x0F0, 0x100, 0x300, EXIT])
    obs = Pass2Observer(SPEC, [CKPT], 0x400)
    gdb.set_breakpoint(EXIT)
    with pytest.raises(MarkerHopFailed):
        obs.drive(gdb, EXIT, 1.0)
