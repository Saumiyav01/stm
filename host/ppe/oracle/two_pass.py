"""Verdicts from a two-pass run: integrity rule (proposal 5.1), bit-band rule (5.2), S_read
(5.3), the ring part of S_state, and the outcome tuple Omega (2.2)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from ppe.oracle.replay import Marker, MarkerEvent, marker_hits
from ppe.oracle.ring import CrcOk, ReadSample, ReadVerdict, read_verdict, ring_invariants_ok
from ppe.oracle.spec import OracleSpec
from ppe.qemu.memtrace import EventKind, TraceRecord
from ppe.schemas.models import InvalidReason, Omega, Outcome

SHIFT_PER_STOP = 188  # FACT-RSP: instruction footprint of one stop; used only to report residuals


def bitband_access(trace: Sequence[TraceRecord]) -> bool:
    """Any logged access in the SRAM bit-band alias range (FACT-BITBAND)."""
    return any(r.kind is EventKind.ALIAS for r in trace)


def marker_sequence(markers: Sequence[Marker], trace: Sequence[TraceRecord]) -> list[tuple[int, str]]:
    """Every marker hit as (icount, marker name), in execution order."""
    return sorted((i, m.name) for m in markers for i in marker_hits(trace, m))


def per_task(seq: Sequence[tuple[int, str]], task_of: Mapping[str, str]) -> dict[str, list[str]]:
    """The marker names of `seq` split by the task that executes them, order kept (ADR-006).
    A marker without a task is a hard error."""
    missing = sorted({n for _, n in seq} - task_of.keys())
    if missing:
        raise ValueError(f"markers without a task: {missing}")
    out: dict[str, list[str]] = {}
    for _, n in seq:
        out.setdefault(task_of[n], []).append(n)
    return out


def interleaving_shift(markers: Sequence[Marker], pass1: Sequence[TraceRecord],
                       pass2: Sequence[TraceRecord]) -> bool:
    """The global (cross-task) marker order differs between Pass 1 and Pass 2. A measured effect
    of the Pass-2 stops (FACT-TICKSTOP, ADR-006), never a validity rule."""
    return ([n for _, n in marker_sequence(markers, pass1)]
            != [n for _, n in marker_sequence(markers, pass2)])


def invalid_reasons(markers: Sequence[Marker], events: Sequence[MarkerEvent],
                    pass1: Sequence[TraceRecord], pass2: Sequence[TraceRecord],
                    pass2_repeat: Sequence[TraceRecord], horizon_read: bool,
                    task_of: Mapping[str, str] | None = None) -> list[InvalidReason]:
    """Integrity rule (proposal 5.1, amended): a run is oracle-invalid, never a recovery failure,
    when (a) a marker PC is not hit the expected number of times, (b) the markers are hit in a
    different order in Pass 2 than in Pass 1, (c) a second Pass 2 with the same inputs gives a
    different marker trace, or (e) an access falls in the bit-band alias. Reason (d), a
    marker-independent predicate differing between stopped and unstopped runs, comes from the
    caller (`determinism_reasons`). With `task_of` (marker name -> task, ADR-006) rule (b)
    compares the order within each task only; without it the global order. There is no icount bound: FACT-TICKSTOP shows the Pass-2 shift
    is not a function of the stop count, so no 188 * stops + eps rule can be stated."""
    reasons: list[InvalidReason] = []
    if bitband_access(pass1) or bitband_access(pass2) or bitband_access(pass2_repeat):
        reasons.append("bitband-access")
    p1 = {m.name: marker_hits(pass1, m) for m in markers}
    p2 = {m.name: marker_hits(pass2, m) for m in markers}
    stopped = {m.name: sum(1 for e in events if e.marker == m.name) for m in markers}
    if (not horizon_read
            or any(len(p1[m.name]) != len(p2[m.name]) for m in markers)
            or any(len(p2[m.name]) != stopped[m.name] for m in markers if m.stop)):
        reasons.append("marker-count")
        return reasons  # k-th hits cannot be paired when the counts differ
    seq1, seq2 = marker_sequence(markers, pass1), marker_sequence(markers, pass2)
    same = (per_task(seq1, task_of) == per_task(seq2, task_of) if task_of is not None
            else [n for _, n in seq1] == [n for _, n in seq2])
    if not same:
        reasons.append("marker-order")
    if seq2 != marker_sequence(markers, pass2_repeat):
        reasons.append("non-repeatable")
    return reasons


def shift_residuals(markers: Sequence[Marker], pass1: Sequence[TraceRecord],
                    pass2: Sequence[TraceRecord]) -> dict[str, list[int]]:
    """Per marker, for each hit: (icount in Pass 2 - icount in Pass 1) - 188 * stops before it.
    A measurement for the V3' report (proposal 5.1), not a validity rule."""
    p1 = {m.name: marker_hits(pass1, m) for m in markers}
    p2 = {m.name: marker_hits(pass2, m) for m in markers}
    if any(len(p1[n]) != len(p2[n]) for n in p1):
        raise ValueError("marker hit counts differ between passes")
    is_stop = {m.name: m.stop for m in markers}
    out: dict[str, list[int]] = {m.name: [] for m in markers}
    before = 0
    for i2, n, k in sorted((i2, n, k) for n, v in p2.items() for k, i2 in enumerate(v)):
        out[n].append(i2 - p1[n][k] - SHIFT_PER_STOP * before)
        before += is_stop[n]
    return out


def determinism_reasons(unstopped: Outcome, stopped: Outcome) -> list[InvalidReason]:
    """V3' check: every predicate that does not depend on a marker value must agree between the
    run without marker stops and the run with them. S_read is deliberately not compared."""
    keys = ("s_state", "s_isolation", "l_others", "l_replacement", "recovered", "terminal")
    same = all(getattr(unstopped, k) == getattr(stopped, k) for k in keys)
    return [] if same else ["determinism"]


def read_verdicts(events: Sequence[MarkerEvent], spec: OracleSpec,
                  crc_ok: CrcOk) -> list[ReadVerdict]:
    """One verdict per `o1_read_return` stop, in order (5.3). A rejected read is not the
    reference for the next accepted one."""
    prev: int | None = None
    out: list[ReadVerdict] = []
    for e in events:
        if e.marker != spec.return_marker:
            continue
        if e.read is None:
            raise ValueError("return-marker event without a read")
        v = read_verdict(e.read, prev, spec, crc_ok)
        out.append(v)
        if v.accepted:
            prev = _seq(e.read, spec)
    return out


def s_read(events: Sequence[MarkerEvent], spec: OracleSpec, crc_ok: CrcOk) -> bool:
    """No accepted read returned an invariant-violating value (5.3), over all return stops."""
    return not any(v.exposed for v in read_verdicts(events, spec, crc_ok))


def _seq(sample: ReadSample, spec: OracleSpec) -> int:
    return int.from_bytes(sample.copyout[spec.seq_off:spec.seq_off + 4], "little")


def ring_after_t3(events: Sequence[MarkerEvent], markers: Sequence[Marker],
                  pass2: Sequence[TraceRecord]) -> bytes | None:
    """The ring image read at the first checkpoint hit after t3, ordered by Pass-2 icount
    (t3 is not a stop, so stop order says nothing about it). None without t3 or checkpoint."""
    t3 = next((m for m in markers if m.name == "t3"), None)
    if t3 is None or not marker_hits(pass2, t3):
        return None
    t3_at = marker_hits(pass2, t3)[-1]  # the final SVC 253
    by_name = {m.name: m for m in markers}
    later = sorted((marker_hits(pass2, by_name[e.marker])[e.hit - 1], e.stop)
                   for e in events if e.ring is not None and e.marker in by_name)
    stops = {e.stop: e for e in events}
    for icount, stop in later:
        if icount > t3_at:
            return stops[stop].ring
    return None


def ring_state_ok(after_t3: bytes | None, horizon_ring: bytes | None, spec: OracleSpec,
                  crc_ok: CrcOk) -> bool:
    """Ring invariants at the first checkpoint after t3 and at the horizon (S_state, 2.2)."""
    if horizon_ring is None:
        raise ValueError("no horizon read")
    rings = ([after_t3] if after_t3 is not None else []) + [horizon_ring]
    return all(ring_invariants_ok(r, spec, crc_ok) for r in rings)


def build_omega(base: Outcome, reasons: Sequence[InvalidReason], read_ok: bool | None,
                ring_ok: bool | None) -> Omega:
    """Omega from the P5 outcome of the Pass-2 run plus the two-pass verdicts.

    `base` supplies S_state's owner part, L_others, L_repl, the terminal and the P5 recovery
    proxy; s_iso, d_out and m_dl stay None until golden frames exist (E1).
    """
    if reasons:
        return Omega(build_id=base.build_id, tool_version=base.tool_version,
                     s_state=None, s_read=None, s_iso=None, l_others=None, l_repl=None,
                     d_out=None, m_dl=None, r=None, t=base.terminal, validity="oracle-invalid",
                     invalid_reasons=list(reasons))
    if read_ok is None or ring_ok is None:
        raise ValueError("a valid run needs both the read and the ring verdict")
    s_state = base.s_state is True and ring_ok
    r = None if base.recovered is None else base.recovered and s_state
    return Omega(build_id=base.build_id, tool_version=base.tool_version, s_state=s_state, s_read=read_ok, s_iso=None, l_others=base.l_others,
                 l_repl=base.l_replacement, d_out=None, m_dl=None, r=r, t=base.terminal,
                 validity="valid", invalid_reasons=[])
