"""V3' calibration (proposal 5.5): cell model, reference model, run predicates, cell runner.

One `calib` ELF serves every cell (firmware/src/calib.rs); a cell is patched into its image
(`calib_params`). A cell is run twice: Pass 1 without marker stops, Pass 2 with the stops of
the production reader (ADR-004). Verdicts describe the Pass-2 run.
"""
from __future__ import annotations

import hashlib
import re
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from ppe.inject.rsp import SP
from ppe.oracle.calib_params import (
    FIELD_CRC,
    FIELD_PAYLOAD,
    FIELD_SEQ,
    FIELD_TAIL,
    MODE_CONSUMER,
    MODE_DOUBLE,
    MODE_GOLDEN,
    MODE_NONE,
    MODE_REPLACEMENT,
    CalParams,
    image_bytes,
    patch_params,
    symbol,
)
from ppe.oracle.replay import (
    Marker,
    MarkerGdb,
    MarkerPass,
    Pass2Observer,
    marker_hits,
    run_marker_pass,
    spec_markers,
    t3_marker,
)
from ppe.oracle.ring import ReadSample, ReadVerdict, ring_invariants_ok, u32
from ppe.oracle.spec import OracleSpec
from ppe.oracle.two_pass import (
    invalid_reasons,
    read_verdicts,
    ring_after_t3,
    ring_state_ok,
    shift_residuals,
)
from ppe.qemu.memtrace import symbol_addrs
from ppe.schemas.models import InvalidReason

START = 0xC0DE_0000  # head/tail start value in firmware/src/calib.rs
LOG_MARKERS = ("calib_corrupt", "calib_repair")
BLOCKED_FACTOR = 2  # L_others tolerance, as in oracle/classify.py (pilot/P05)
REC_SIZE = 24
CRC_COVERED = 20  # seq + payload[4]
TICKS_SYMBOL = re.compile(r"^_ZN6hopter4time5TICKS17h[0-9a-f]{16}E$")  # FACT-TICKSTOP


def crc_ok(raw: bytes) -> bool:
    """zlib.crc32 over seq and payload, little endian (firmware `crc_of`)."""
    return zlib.crc32(raw[:CRC_COVERED]) == u32(raw, CRC_COVERED)


@dataclass(frozen=True)
class Cell:
    mode: int
    field: int
    width: int
    long_window: bool

    @property
    def label(self) -> str:
        m = {MODE_CONSUMER: "consumer", MODE_REPLACEMENT: "replacement", MODE_NONE: "none",
             MODE_DOUBLE: "double", MODE_GOLDEN: "golden"}[self.mode]
        f = {FIELD_TAIL: "tail", FIELD_SEQ: "seq", FIELD_PAYLOAD: "payload",
             FIELD_CRC: "crc"}[self.field]
        return f"{m}/{f}/{self.width}B/{'long' if self.long_window else 'short'}"

    def params(self) -> CalParams:
        return CalParams(self.mode, self.field, self.width, self.long_window)


def matrix() -> list[Cell]:
    """Proposal 5.5: 4 fields x 3 widths x 2 windows x 4 reader modes."""
    return [Cell(m, f, w, lw)
            for m in (MODE_CONSUMER, MODE_REPLACEMENT, MODE_NONE, MODE_DOUBLE)
            for f in (FIELD_TAIL, FIELD_SEQ, FIELD_PAYLOAD, FIELD_CRC)
            for w in (1, 2, 4) for lw in (False, True)]


GOLDEN = Cell(MODE_GOLDEN, FIELD_TAIL, 4, False)


# ---- reference model: what the cell implies, independent of any copy-out value -------------

def expected_read(cell: Cell, in_window: bool) -> tuple[bool, bool]:
    """(accepted, exposed) for one read. The reader accepts iff the copy-out crc matches, and the
    crc covers seq and payload, so a torn word in the slot (seq, payload, crc) is rejected by the
    reader itself. Only a torn `tail` yields an accepted read whose counters break invariant 1."""
    if not in_window:
        return True, False
    if cell.field == FIELD_TAIL:
        return True, True
    return False, False


# ---- ELF-derived spec ------------------------------------------------------------------------

def ring_offset(elf: Path) -> int:
    """Offset of Ring inside the `O1` Mutex image: the (head, tail) = (START, START) pair, and
    nothing but the Ring after it (measured; Mutex<Ring> is not the Mutex<u32> of FACT-OFF)."""
    addr, size = symbol(elf, "O1")
    img = image_bytes(elf, addr, size)
    at = img.find(START.to_bytes(4, "little") * 2)
    ring_len = 8 + 16 * REC_SIZE
    if at < 0 or img.find(START.to_bytes(4, "little") * 2, at + 1) >= 0:
        raise ValueError(f"{elf}: expected exactly one (head, tail) start pair in O1")
    if at + ring_len != size or set(img[at + 8:at + ring_len]) != {0}:
        raise ValueError(f"{elf}: O1 image is not [mutex header][Ring] with empty slots")
    return at


def calib_spec(elf: Path, copyout_sp_off: int) -> OracleSpec:
    return OracleSpec(
        o1_symbol="O1", ring_off=ring_offset(elf), head_off=0, tail_off=4, slots_off=8,
        n_slots=16, rec_size=REC_SIZE, seq_off=0, crc_off=CRC_COVERED, copyout_sp_off=copyout_sp_off,
        entry_marker="o1_read_entry", return_marker="o1_read_return",
        checkpoint_markers=("o1_ckpt",))  # offsets: #[repr(C)] Ring/Rec


def tick_addr(elf: Path) -> int:
    hits = [a for n, a in symbol_addrs(elf).items() if TICKS_SYMBOL.match(n)]
    if len(hits) != 1:
        raise ValueError(f"{elf}: expected one hopter TICKS symbol, found {len(hits)}")
    return hits[0]


class _OffsetProbe(Pass2Observer):
    """Measures `r0 - SP` at `o1_read_return`: the copy-out buffer's SP-relative address."""

    offsets: list[int]

    def _read(self, gdb: MarkerGdb, m: Marker) -> tuple[ReadSample | None, bytes | None]:
        if m.name == self.spec.return_marker:
            self.offsets.append(gdb.read_reg(0) - gdb.read_reg(SP))
        return None, None


def measure_copyout_offset(elf: Path, so: Path, workdir: Path, horizon_s: float = 120.0) -> int:
    """Run the golden cell with stops and return the one SP offset every read agrees on."""
    syms = symbol_addrs(elf)
    spec = calib_spec(elf, 0)
    ms = spec_markers(spec, syms, LOG_MARKERS)
    gold = patch_params(elf, workdir / "offset.elf", GOLDEN.params())
    obs = _OffsetProbe(spec, ms, syms["O1"] + spec.ring_off)
    obs.offsets = []
    run_marker_pass(gold, so, [m.pc for m in ms], obs, workdir / "offset", horizon_s)
    if not obs.offsets or len(set(obs.offsets)) != 1 or obs.offsets[0] < 0:
        raise ValueError(f"copy-out offset not constant or negative: {sorted(set(obs.offsets))}")
    return obs.offsets[0]


class _TickProbe(Pass2Observer):
    """Reads Hopter's tick counter at every stop (diagnostic of FACT-TICKSTOP, not oracle input)."""

    tick_at: int
    ticks: list[tuple[str, int]]

    def _read(self, gdb: MarkerGdb, m: Marker) -> tuple[ReadSample | None, bytes | None]:
        self.ticks.append((m.name, u32(gdb.read_mem(self.tick_at, 4), 0)))
        return None, None


def measure_tick_per_stop(elf: Path, so: Path, workdir: Path,
                          horizon_s: float = 120.0) -> list[int]:
    """For each consumer iteration: Hopter ticks between the `o1_read_entry` stop and the
    `o1_read_return` stop of the same read. Those are 7k instructions apart, so no real tick
    separates them; the ticks that elapse are the ones the debugger stops add. Between the two
    reads there are two stops (the hop after the entry stop, then the return stop)."""
    syms = symbol_addrs(elf)
    spec = calib_spec(elf, 0)
    ms = spec_markers(spec, syms, LOG_MARKERS)
    gold = patch_params(elf, workdir / "tick.elf", GOLDEN.params())
    obs = _TickProbe(spec, ms, syms["O1"] + spec.ring_off)
    obs.tick_at, obs.ticks = tick_addr(elf), []
    run_marker_pass(gold, so, [m.pc for m in ms], obs, workdir / "tick", horizon_s)
    out: list[int] = []
    for a, b in pairwise(obs.ticks):
        if (a[0], b[0]) == (spec.entry_marker, spec.return_marker):
            out.append(b[1] - a[1])
    return out


# ---- run predicates (calibration definitions of the proposal 2.2 fields) ---------------------

@dataclass(frozen=True)
class GoldenRef:
    max_ckpt_gap: int
    ckpt_hits: int


@dataclass(frozen=True)
class Predicates:
    s_state: bool  # ring invariants at the horizon: marker independent
    l_others: bool  # the consumer's checkpoints are never more than 2x the golden gap apart
    l_repl: bool | None  # replacement mode: unwinding happened and a read followed t3
    r: bool  # all golden checkpoints reached, terminal none, S_state, L_repl where defined
    t: str  # "none" at the exit stop, "hang" on timeout
    s_iso: None = None  # the calibration firmware emits no frames


def golden_ref(ckpt_hits: Sequence[int]) -> GoldenRef:
    """Reference cadence of the consumer's checkpoints in a golden run of the same regime."""
    return GoldenRef(max((b - a for a, b in pairwise(ckpt_hits)), default=0), len(ckpt_hits))


def predicates(mp: MarkerPass, markers: Sequence[Marker], spec: OracleSpec, cell: Cell,
               ref: GoldenRef) -> Predicates:
    if mp.horizon_ring is None:
        raise ValueError("no horizon read")
    by = {m.name: m for m in markers}
    ckpt = marker_hits(mp.trace, by[spec.checkpoint_markers[0]])
    s_state = ring_invariants_ok(mp.horizon_ring, spec, crc_ok)
    l_others = max((b - a for a, b in pairwise(ckpt)), default=0) <= BLOCKED_FACTOR * ref.max_ckpt_gap
    l_repl: bool | None = None
    if cell.mode == MODE_REPLACEMENT:
        t3 = by.get("t3")
        t3_hits = marker_hits(mp.trace, t3) if t3 else []
        returns = marker_hits(mp.trace, by[spec.return_marker])
        l_repl = bool(t3_hits) and any(i > t3_hits[-1] for i in returns)
    t = "hang" if mp.timed_out else "none"
    r = (t == "none" and s_state and len(ckpt) == ref.ckpt_hits and l_repl is not False)
    return Predicates(s_state, l_others, l_repl, r, t)


def determinism_diff(a: Predicates, b: Predicates) -> list[str]:
    """Marker-independent predicates that differ between the no-stop and the stopped run."""
    return [k for k in ("s_state", "l_others", "l_repl", "r", "t", "s_iso")
            if getattr(a, k) != getattr(b, k)]


# ---- cell runner ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ReadObs:
    icount: int
    in_window: bool
    accepted: bool
    exposed: bool
    expect_accepted: bool
    expect_exposed: bool


@dataclass(frozen=True)
class CellResult:
    cell: Cell
    reads: list[ReadObs]
    window: tuple[int, int] | None
    invalid: list[InvalidReason]
    determinism: list[str]
    state_violation_in_window: bool
    residuals: dict[str, list[int]]
    pass2_hash: str
    wall_s: float

    @property
    def in_window(self) -> list[ReadObs]:
        return [r for r in self.reads if r.in_window]

    @property
    def violations(self) -> int:
        return sum(r.exposed for r in self.reads)

    @property
    def valid_reads(self) -> int:
        return sum(r.accepted and not r.exposed for r in self.reads)

    @property
    def false_positives(self) -> int:
        return sum(r.exposed and not r.expect_exposed for r in self.reads)

    @property
    def false_negatives(self) -> int:
        return sum(r.expect_exposed and not r.exposed for r in self.reads)

    @property
    def accept_mismatches(self) -> int:
        return sum(r.accepted != r.expect_accepted for r in self.reads)


@dataclass(frozen=True)
class CellEnv:
    """Everything a worker needs; plain data so it can cross a process boundary."""

    elf: Path
    so: Path
    workdir: Path
    spec: OracleSpec
    golden_unstopped: GoldenRef
    golden_stopped: GoldenRef
    horizon_s: float = 120.0


def _passes(env: CellEnv, cell: Cell, tag: str) -> tuple[MarkerPass, MarkerPass, list[Marker]]:
    syms = symbol_addrs(env.elf)
    elf = patch_params(env.elf, env.workdir / f"{tag}.elf", cell.params())
    base = spec_markers(env.spec, syms, LOG_MARKERS)
    sites = [m.pc for m in base]
    ring = syms[env.spec.o1_symbol] + env.spec.ring_off
    p1 = run_marker_pass(elf, env.so, sites, Pass2Observer(env.spec, [], ring),
                         env.workdir / f"{tag}.p1", env.horizon_s)
    t3 = t3_marker(p1.trace)
    markers = [*base, *([t3] if t3 else [])]
    p2 = run_marker_pass(elf, env.so, sites, Pass2Observer(env.spec, markers, ring),
                         env.workdir / f"{tag}.p2", env.horizon_s)
    return p1, p2, markers


def _repeat_pass2(env: CellEnv, cell: Cell, tag: str, markers: list[Marker]) -> MarkerPass:
    """A second Pass 2 with identical inputs, for the repeatability check (proposal 5.1)."""
    syms = symbol_addrs(env.elf)
    elf = patch_params(env.elf, env.workdir / f"{tag}.elf", cell.params())
    sites = [m.pc for m in markers if m.name != "t3"]
    ring = syms[env.spec.o1_symbol] + env.spec.ring_off
    return run_marker_pass(elf, env.so, sites, Pass2Observer(env.spec, markers, ring),
                           env.workdir / f"{tag}.p2b", env.horizon_s)


def trace_hash(mp: MarkerPass) -> str:
    h = hashlib.sha256()
    for r in mp.trace:
        h.update(repr(tuple(r)).encode())
    return h.hexdigest()


def run_cell(env: CellEnv, cell: Cell, tag: str) -> CellResult:
    p1, p2, markers = _passes(env, cell, tag)
    spec = env.spec
    by = {m.name: m for m in markers}
    p2b = _repeat_pass2(env, cell, tag, markers)
    reasons = invalid_reasons(markers, p2.events, p1.trace, p2.trace, p2b.trace,
                              p2.horizon_ring is not None)
    det = determinism_diff(predicates(p1, markers, spec, cell, env.golden_unstopped),
                           predicates(p2, markers, spec, cell, env.golden_stopped))
    if det:
        reasons.append("determinism")
    corrupt, repair = marker_hits(p2.trace, by["calib_corrupt"]), marker_hits(p2.trace, by["calib_repair"])
    window = (corrupt[0], repair[0]) if corrupt and repair else None
    verdicts: list[ReadVerdict] = read_verdicts(p2.events, spec, crc_ok)
    ret_hits = marker_hits(p2.trace, by[spec.return_marker])
    reads: list[ReadObs] = []
    for k, v in enumerate(verdicts):
        at = ret_hits[k]
        inside = window is not None and window[0] < at < window[1]
        ea, ee = expected_read(cell, inside)
        reads.append(ReadObs(at, inside, v.accepted, v.exposed, ea, ee))
    in_win_state_bad = False
    if window:
        for e in p2.events:
            if e.marker == spec.checkpoint_markers[0] and e.ring is not None:
                at = marker_hits(p2.trace, by[e.marker])[e.hit - 1]
                if window[0] < at < window[1] and not ring_invariants_ok(e.ring, spec, crc_ok):
                    in_win_state_bad = True
    return CellResult(cell, reads, window, reasons, det, in_win_state_bad,
                      shift_residuals(markers, p1.trace, p2.trace), trace_hash(p2),
                      p1.wall_s + p2.wall_s + p2b.wall_s)


@dataclass(frozen=True)
class GoldenResult:
    flags: int  # exposed reads
    rejected: int
    reads: int
    ring_ok: bool
    invalid: list[InvalidReason]
    pass2_hash: str


def run_golden_stopped(env: CellEnv, tag: str, p1: MarkerPass, p2_ref: MarkerPass,
                       markers: list[Marker]) -> GoldenResult:
    """One stopped golden run, judged against the Pass-1 trace and a reference Pass 2 of the same
    firmware (the repeatability check)."""
    syms = symbol_addrs(env.elf)
    elf = patch_params(env.elf, env.workdir / f"{tag}.elf", GOLDEN.params())
    ring = syms[env.spec.o1_symbol] + env.spec.ring_off
    sites = [m.pc for m in markers if m.name != "t3"]
    p2 = run_marker_pass(elf, env.so, sites, Pass2Observer(env.spec, markers, ring),
                         env.workdir / f"{tag}.p2", env.horizon_s)
    verdicts = read_verdicts(p2.events, env.spec, crc_ok)
    reasons = invalid_reasons(markers, p2.events, p1.trace, p2.trace, p2_ref.trace,
                              p2.horizon_ring is not None)
    ring_ok = p2.horizon_ring is not None and ring_state_ok(
        ring_after_t3(p2.events, markers, p2.trace), p2.horizon_ring, env.spec, crc_ok)
    return GoldenResult(sum(v.exposed for v in verdicts), sum(not v.accepted for v in verdicts),
                        len(verdicts), ring_ok, reasons, trace_hash(p2))

