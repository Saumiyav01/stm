"""Gate P8a: two-pass oracle (ADR-004). Synthetic traces for the verdicts, a fake gdbstub for the
Pass-2 driver, and one real QEMU run for the bit-band rule (FACT-BITBAND)."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest
from ppe.inject.qemu_replay import exit_breakpoint
from ppe.inject.rsp import PC, SP, Gdb, Stop
from ppe.oracle.replay import (
    Marker,
    MarkerEvent,
    MarkerHopFailed,
    Pass2Observer,
    insn_size,
    marker_hits,
    spec_markers,
    t3_marker,
)
from ppe.oracle.ring import U32, ReadSample, ring_invariants_ok
from ppe.oracle.spec import OracleSpec
from ppe.oracle.two_pass import (
    SHIFT_PER_STOP,
    build_omega,
    determinism_reasons,
    invalid_reasons,
    ring_after_t3,
    ring_state_ok,
    s_read,
    shift_residuals,
)
from ppe.qemu import launch
from ppe.qemu.memtrace import EventKind, TraceRecord, read_trace
from ppe.schemas.models import Omega, Outcome, derive_labels

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "memtrace" / "memtrace.so"
BUILD = "a" * 64

SPEC = OracleSpec(o1_symbol="O1", ring_off=0, head_off=0, tail_off=4, slots_off=8, n_slots=16,
                  rec_size=24, seq_off=0, crc_off=20, copyout_sp_off=0x10,
                  entry_marker="o1_read_entry", return_marker="o1_read_return",
                  checkpoint_markers=("o1_ckpt",))


def rec(seq: int, payload: int = 7, good: bool = True) -> bytes:
    """Rec = seq, payload[4], crc. Toy crc (test only): sum of the five words."""
    words = [seq, payload, payload + 1, payload + 2, payload + 3]
    crc = sum(words) & U32
    return b"".join(w.to_bytes(4, "little") for w in [*words, crc if good else crc ^ 1])


def crc_ok(raw: bytes) -> bool:
    w = [int.from_bytes(raw[i:i + 4], "little") for i in range(0, 24, 4)]
    return sum(w[:5]) & U32 == w[5]


def ring(head: int, tail: int, seqs: dict[int, int] | None = None, bad: set[int] | None = None
         ) -> bytes:
    """Ring image; slot for counter i holds seq = i + 1 unless overridden."""
    slots = [rec(0)] * 16
    for n in range((tail - head) & U32):  # counters are free-running u32
        i = (head + n) & U32
        slots[i % 16] = rec((seqs or {}).get(i, (n + 1) & U32), good=i not in (bad or set()))
    return head.to_bytes(4, "little") + tail.to_bytes(4, "little") + b"".join(slots)


def outcome(**kw: object) -> Outcome:
    d: dict[str, object] = {
        "build_id": BUILD, "tool_version": "t", "s_state": True, "s_read": None,
        "s_isolation": None, "l_others": True, "l_replacement": True, "max_blocked_icount": 0,
        "d_out": None, "missed_deadlines": None, "recovered": True, "terminal": "none",
        "detected": None, "t": {"t0": 1, "t1": 2, "t2": 3, "t3": 4, "t4": None}, "label": "x"}
    return Outcome.model_validate({**d, **kw})


def ret_event(sample: ReadSample, stop: int = 0) -> MarkerEvent:
    return MarkerEvent(SPEC.return_marker, stop + 1, stop, read=sample)


# ---- (a)-(c) read verdict -------------------------------------------------------------------

def test_a_clean_accepted_read_is_recovered_clean() -> None:
    ev = [ret_event(ReadSample(rec(1), head=1, tail=3), 0),
          ret_event(ReadSample(rec(2), head=2, tail=3), 1)]
    assert s_read(ev, SPEC, crc_ok) is True
    omega = build_omega(outcome(), [], True, True)
    assert omega.validity == "valid" and omega.s_read is True
    # s_iso needs the golden frames (E1); supplied here to exercise the label
    assert derive_labels(omega.model_copy(update={"s_iso": True})) == {"recovered-clean"}


def test_b_torn_copyout_is_exposed() -> None:
    # accepted (crc-valid) but its seq skips: a stale/torn slot returned to the application
    torn = [ret_event(ReadSample(rec(1), 1, 3), 0), ret_event(ReadSample(rec(5), 2, 3), 1)]
    assert s_read(torn, SPEC, crc_ok) is False
    # counters violate invariant 1 at the marker: count = tail - head = 17 > 16
    assert s_read([ret_event(ReadSample(rec(1), 0, 17))], SPEC, crc_ok) is False
    omega = build_omega(outcome(), [], False, True)
    assert omega.s_read is False
    assert derive_labels(omega) == {"recovered-with-exposure"}


def test_c_crc_rejected_read_is_not_exposed() -> None:
    ev = [ret_event(ReadSample(rec(1), 1, 3), 0),
          ret_event(ReadSample(rec(9, good=False), 2, 3), 1)]  # rejected by the reader's crc
    assert s_read(ev, SPEC, crc_ok) is True
    # the rejected read must not become the reference for the next accepted one
    ev.append(ret_event(ReadSample(rec(2), 2, 3), 2))
    assert s_read(ev, SPEC, crc_ok) is True


def test_wraparound_counters() -> None:
    head = U32 - 1
    assert s_read([ret_event(ReadSample(rec(1), head, (head + 3) & U32))], SPEC, crc_ok) is True
    # tail behind head: count = 2**32 - 2 > 16, exposed
    assert s_read([ret_event(ReadSample(rec(1), 5, 3))], SPEC, crc_ok) is False


def test_ring_invariants_at_checkpoints() -> None:
    assert ring_invariants_ok(ring(0, 5), SPEC, crc_ok)
    assert ring_invariants_ok(ring(U32 - 1, 3), SPEC, crc_ok)  # wraps; slots use counter % 16
    assert not ring_invariants_ok(ring(0, 17), SPEC, crc_ok)  # count > 16
    assert not ring_invariants_ok(ring(0, 5, bad={2}), SPEC, crc_ok)  # live slot, bad crc
    assert not ring_invariants_ok(ring(0, 5, seqs={3: 9}), SPEC, crc_ok)  # non-consecutive seq
    bad = ring(0, 5, bad={2})
    assert not ring_state_ok(bad, ring(0, 5), SPEC, crc_ok)  # bad ring at the checkpoint
    assert ring_state_ok(None, ring(0, 5), SPEC, crc_ok)  # no t3: only the horizon counts
    assert not ring_state_ok(None, ring(0, 5, bad={1}), SPEC, crc_ok)
    # the first checkpoint hit after t3 (by Pass-2 icount, t3 is not a stop)
    ckpt = Marker("o1_ckpt", 0x200)
    p2 = [site(900, 0x200), svc(1000, 0x300), site(1100, 0x200), site(1200, 0x200)]
    evs = [MarkerEvent("o1_ckpt", i + 1, i, ring=ring(0, 5 + i)) for i in range(3)]
    assert ring_after_t3(evs, [ckpt, T3], p2) == ring(0, 6)  # hit 2 is the first after t3
    assert ring_after_t3(evs, [ckpt, T3], p2[:1]) is None  # no unwinding


# ---- (d) oracle-invalid ---------------------------------------------------------------------

ENTRY, RET, T3 = Marker("o1_read_entry", 0x100), Marker("o1_read_return", 0x104), \
    Marker("t3", 0x300, via_svc=True, stop=False)
MARKERS = [ENTRY, RET, T3]


def site(insn: int, pc: int) -> TraceRecord:
    return TraceRecord(insn, pc, 0, EventKind.SITE, 0)


def svc(insn: int, pc: int, n: int = 253) -> TraceRecord:
    return TraceRecord(insn, pc, n, EventKind.SVC, 0)


def traces(shift: int = SHIFT_PER_STOP, extra: int = 0
           ) -> tuple[list[TraceRecord], list[TraceRecord]]:
    """Pass 1 hits (entry, return, t3) at 1000, 2000, 3000; in Pass 2 the k-th stop before a
    hit delays it by `shift` (+ `extra` on the last)."""
    p1 = [site(1000, 0x100), site(2000, 0x104), svc(3000, 0x300)]
    p2 = [site(1000, 0x100), site(2000 + shift, 0x104), svc(3000 + 2 * shift + extra, 0x300)]
    return p1, p2


def events(markers: list[Marker]) -> list[MarkerEvent]:
    return [MarkerEvent(m.name, 1, i) for i, m in enumerate(m for m in markers if m.stop)]


def test_d_exact_shift_is_valid() -> None:
    p1, p2 = traces()
    assert invalid_reasons(MARKERS, events(MARKERS), p1, p2, p2, True) == []


def test_d_large_uniform_shift_is_not_invalid() -> None:
    """No icount bound: FACT-TICKSTOP says the shift is not predictable, so size is irrelevant."""
    p1, p2 = traces(extra=100_000)
    assert invalid_reasons(MARKERS, events(MARKERS), p1, p2, p2, True) == []


def test_d_marker_order_change_is_invalid_not_a_failure() -> None:
    p1, p2 = traces()
    swapped = [site(2188, 0x100), site(1000, 0x104), svc(3376, 0x300)]  # return before entry
    reasons = invalid_reasons(MARKERS, events(MARKERS), p1, swapped, swapped, True)
    assert reasons == ["marker-order"]
    omega = build_omega(outcome(recovered=False, s_state=False), reasons, None, None)
    assert omega.validity == "oracle-invalid" and omega.r is None and omega.s_state is None
    assert derive_labels(omega) == frozenset()  # never a recovery failure or any other label


def test_d_non_repeatable_pass2_is_invalid() -> None:
    p1, p2 = traces()
    again = [TraceRecord(r.insn + 7, r.pc, r.addr, r.kind, r.size) for r in p2]
    assert invalid_reasons(MARKERS, events(MARKERS), p1, p2, again, True) == ["non-repeatable"]


def test_d_marker_count_mismatch_is_invalid() -> None:
    p1, p2 = traces()
    assert invalid_reasons(MARKERS, events(MARKERS), p1, p2[:-1], p2[:-1], True) == ["marker-count"]
    assert invalid_reasons(MARKERS, events(MARKERS), p1, p2, p2, False) == ["marker-count"]
    # the plugin saw the hit but the driver did not stop there
    assert invalid_reasons(MARKERS, events(MARKERS)[:-1], p1, p2, p2, True) == ["marker-count"]


def test_d_bitband_alias_access_is_invalid() -> None:
    p1, p2 = traces()
    alias = TraceRecord(1500, 0x120, 0x22000004, EventKind.ALIAS, 4)  # FACT-BITBAND
    for a, b in ((p1 + [alias], p2), (p1, p2 + [alias])):
        reasons = invalid_reasons(MARKERS, events(MARKERS), a, b, b, True)
        assert "bitband-access" in reasons
    assert derive_labels(build_omega(outcome(), reasons, None, None)) == frozenset()



def test_determinism_check_ignores_s_read() -> None:
    a = outcome()
    assert determinism_reasons(a, a.model_copy(update={"s_read": False})) == []
    assert determinism_reasons(a, a.model_copy(update={"l_others": False})) == ["determinism"]


def test_omega_validator_and_labels() -> None:
    with pytest.raises(ValueError, match="oracle-invalid"):
        Omega(build_id=BUILD, tool_version="t", s_state=True, s_read=None, s_iso=None,
              l_others=None, l_repl=None, d_out=None, m_dl=None, r=None, t="none",
              validity="oracle-invalid", invalid_reasons=["marker-count"])
    with pytest.raises(ValueError, match="invalid_reasons"):
        Omega(build_id=BUILD, tool_version="t", s_state=True, s_read=True, s_iso=True,
              l_others=True, l_repl=True, d_out=None, m_dl=None, r=True, t="none",
              validity="valid", invalid_reasons=["marker-count"])
    base: dict[str, object] = {"build_id": BUILD, "tool_version": "t", "d_out": None,
                               "m_dl": None, "t": "none", "validity": "valid",
                               "invalid_reasons": []}
    stuck = Omega.model_validate({**base, "s_state": True, "s_read": True, "s_iso": True,
                                  "l_others": False, "l_repl": True, "r": False})
    assert derive_labels(stuck) == {"safe-but-stuck"}
    b0_stuck = Omega.model_validate({**base, "s_state": True, "s_read": True, "s_iso": None,
                                     "l_others": False, "l_repl": None, "r": None})
    assert derive_labels(b0_stuck) == {"safe-but-stuck"}  # l_repl n/a is neutral
    unsafe = Omega.model_validate({**base, "s_state": False, "s_read": True, "s_iso": None,
                                   "l_others": True, "l_repl": None, "r": None})
    assert derive_labels(unsafe) == {"unsafe-but-running"}


def test_valid_run_requires_verdicts() -> None:
    with pytest.raises(ValueError, match="needs both"):
        build_omega(outcome(), [], None, True)


# ---- Pass-2 driver on a fake gdbstub --------------------------------------------------------

class FakeGdb:
    """Executes a fixed pc sequence. Like QEMU 6.2 (FACT-RSP), `c` at an address that holds a
    breakpoint re-reports it without executing."""

    def __init__(self, program: list[int], mem: bytearray, sp: int) -> None:
        self.program, self.mem, self.sp, self.i = program, mem, sp, 0
        self.bps: set[int] = set()
        self.cur = program[0]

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
        return {PC: self.cur, SP: self.sp}[n]

    def read_mem(self, addr: int, length: int) -> bytes:
        return bytes(self.mem[addr:addr + length])


RING_AT, SP_AT, EXIT = 0x400, 0x800, 0x200


def fake(program: list[int], hop_ok: bool = True) -> tuple[FakeGdb, Pass2Observer]:
    mem = bytearray(0x1000)
    mem[0x100:0x102] = (0xBF00).to_bytes(2, "little")  # nop: 16-bit
    mem[0x104:0x106] = (0xF04F).to_bytes(2, "little")  # first half of a 32-bit mov.w
    mem[RING_AT:RING_AT + SPEC.ring_len] = ring(1, 3)
    mem[SP_AT + SPEC.copyout_sp_off:SP_AT + SPEC.copyout_sp_off + 24] = rec(1)
    if not hop_ok:
        program = [p for p in program if p != 0x108]
    obs = Pass2Observer(SPEC, [ENTRY, RET], RING_AT)
    gdb = FakeGdb(program, mem, SP_AT)
    gdb.set_breakpoint(EXIT)  # `inject` sets the exit breakpoint before handing over
    return gdb, obs


def test_driver_stops_reads_and_hops() -> None:
    gdb, obs = fake([0x0F0, 0x100, 0x102, 0x104, 0x108, 0x100, 0x102, 0x104, 0x108, EXIT])
    stop = obs.drive(gdb, EXIT, 1.0)
    assert not stop.exited and gdb.cur == EXIT
    assert [(e.marker, e.hit) for e in obs.events] == [
        ("o1_read_entry", 1), ("o1_read_return", 1), ("o1_read_entry", 2), ("o1_read_return", 2)]
    assert [e.stop for e in obs.events] == [0, 1, 2, 3]
    sample = obs.events[1].read
    assert sample == ReadSample(rec(1), head=1, tail=3)  # copy-out at SP + offset, counters
    assert obs.events[0].read is None
    assert gdb.bps == {0x100, 0x104, EXIT}  # hop breakpoints removed, marker breakpoints restored
    obs.at_horizon(gdb)
    assert obs.horizon_ring == ring(1, 3)[:SPEC.ring_len]


def test_driver_fails_when_marker_is_not_straight_line() -> None:
    gdb, obs = fake([0x100, 0x102, 0x104, 0x300, EXIT])  # 0x104 is 4 bytes, falls to 0x108
    with pytest.raises(MarkerHopFailed):
        obs.drive(gdb, EXIT, 1.0)


def test_insn_size() -> None:
    assert insn_size(0xBF00) == 2 and insn_size(0xF04F) == 4 and insn_size(0xE92D) == 4


# ---- marker location ------------------------------------------------------------------------

def test_markers_from_symbols_and_pass1() -> None:
    syms = {"o1_read_entry": 0x101, "o1_read_return": 0x105, "o1_ckpt": 0x201}
    assert [m.pc for m in spec_markers(SPEC, syms)] == [0x100, 0x104, 0x200]  # thumb bit dropped
    with pytest.raises(ValueError, match="o1_ckpt"):
        spec_markers(SPEC, {"o1_read_entry": 1, "o1_read_return": 5})
    p1 = [svc(10, 0x300), svc(20, 0x310), svc(30, 0x308, 252)]
    t3 = t3_marker(p1)
    assert t3 == Marker("t3", 0x310, via_svc=True, stop=False) and marker_hits(p1, t3) == [20]
    assert t3_marker([site(1, 0x100)]) is None


# ---- real QEMU: the bit-band rule needs the plugin to log the alias ---------------------------

def build_bitband_elf(tmp_path: Path) -> Path:
    for tool in ("arm-none-eabi-as", "arm-none-eabi-ld"):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} not installed")
    src = ROOT / "validation" / "fixtures"
    elf = tmp_path / "bitband.elf"
    for argv in (["arm-none-eabi-as", "-mcpu=cortex-m4", "-o", str(tmp_path / "b.o"),
                  str(src / "bitband.S")],
                 ["arm-none-eabi-ld", "-T", str(src / "bitband.ld"), "-o", str(elf),
                  str(tmp_path / "b.o")]):
        assert subprocess.run(argv, check=False).returncode == 0
    return elf


def test_bitband_alias_is_live(tmp_path: Path) -> None:
    """FACT-BITBAND: a store of 1 to 0x22000000 sets bit 0 of the word at 0x20000000."""
    elf = build_bitband_elf(tmp_path)
    exit_pc = exit_breakpoint(elf)
    sock = Path(tempfile.mkdtemp(prefix="ppe"))
    debug = launch.Debug(sock / "gdb", sock / "qmp")
    with (tmp_path / "qemu.log").open("wb") as log:
        proc = launch.start(launch.build_cmdline(elf, None, debug), log)
        try:
            for _ in range(500):
                if debug.gdb_sock.exists():
                    break
                time.sleep(0.02)
            gdb = Gdb.connect(debug.gdb_sock, 10.0)
            gdb.set_breakpoint(exit_pc)
            assert not gdb.cont(20.0).exited
            word = int.from_bytes(gdb.read_mem(0x20000000, 4), "little")
            copy = int.from_bytes(gdb.read_mem(0x20000004, 4), "little")
            gdb.close()
        finally:
            proc.kill()
            proc.wait()
            shutil.rmtree(sock)
    assert (word, copy) == (1, 1)


def test_plugin_logs_bitband_alias(tmp_path: Path) -> None:
    r = subprocess.run(["make", "-C", str(PLUGIN.parent)], capture_output=True, text=True,
                       check=False)
    assert r.returncode == 0, r.stderr
    elf = build_bitband_elf(tmp_path)
    out = tmp_path / "t.trace"
    res = launch.run(elf, 20.0, launch.Plugin(PLUGIN, (f"out={out}",)))
    assert not res.timed_out and res.returncode == 0
    trace = read_trace(out)
    alias = [r for r in trace if r.kind is EventKind.ALIAS]
    assert [(r.addr, r.size) for r in alias] == [(0x22000000, 4)]
    from ppe.oracle.two_pass import bitband_access
    assert bitband_access(trace)
    assert [r.kind for r in trace if r.kind is not EventKind.ALIAS] == [EventKind.LOAD,
                                                                        EventKind.STORE]


def test_shift_residuals_are_zero_for_an_exact_model_and_show_drift() -> None:
    p1, p2 = traces()
    assert shift_residuals(MARKERS, p1, p2) == {"o1_read_entry": [0], "o1_read_return": [0],
                                                "t3": [0]}
    p1, p2 = traces(extra=7)
    assert shift_residuals(MARKERS, p1, p2)["t3"] == [7]
