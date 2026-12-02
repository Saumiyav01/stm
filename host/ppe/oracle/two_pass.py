"""Verdicts from a two-pass run: integrity rule (proposal 5.1), bit-band rule (5.2), S_read
(5.3), the ring part of S_state, and the outcome tuple Omega (2.2)."""
from __future__ import annotations

from collections.abc import Sequence

from ppe.oracle.replay import Marker, MarkerEvent, marker_hits
from ppe.oracle.ring import CrcOk, ReadSample, read_verdict, ring_invariants_ok
from ppe.oracle.spec import OracleSpec
from ppe.qemu.memtrace import EventKind, TraceRecord
from ppe.schemas.models import InvalidReason, Omega, Outcome

SHIFT_PER_STOP = 188  # FACT-RSP: ~188 instructions of SysTick shift per breakpoint stop


def bitband_access(trace: Sequence[TraceRecord]) -> bool:
    """Any logged access in the SRAM bit-band alias range (FACT-BITBAND)."""
    return any(r.kind is EventKind.ALIAS for r in trace)


def invalid_reasons(markers: Sequence[Marker], events: Sequence[MarkerEvent],
                    pass1: Sequence[TraceRecord], pass2: Sequence[TraceRecord],
                    spec: OracleSpec, horizon_read: bool) -> list[InvalidReason]:
    """Integrity rule: a run is oracle-invalid, never a recovery failure, when a marker PC is
    not hit the expected number of times, a hit leaves the 188 * stops + eps bound, or an access
    falls in the bit-band alias. (The determinism reason comes from `determinism_reasons`.)"""
    reasons: list[InvalidReason] = []
    if bitband_access(pass1) or bitband_access(pass2):
        reasons.append("bitband-access")
    p1 = {m.name: marker_hits(pass1, m) for m in markers}
    p2 = {m.name: marker_hits(pass2, m) for m in markers}
    stopped = {m.name: sum(1 for e in events if e.marker == m.name) for m in markers}
    if (not horizon_read or any(len(p1[n]) != len(p2[n]) or len(p2[n]) != stopped[n]
                                for n in p1)):
        reasons.append("marker-count")
        return reasons  # k-th hits cannot be paired when the counts differ
    # stops before each hit = marker hits earlier in Pass 2 (each is one gdb stop)
    hits = sorted((i2, n, k) for n, v in p2.items() for k, i2 in enumerate(v))
    for before, (i2, n, k) in enumerate(hits):
        if abs(i2 - p1[n][k]) > SHIFT_PER_STOP * before + spec.shift_eps:
            reasons.append("shift-bound")
            break
    return reasons


def determinism_reasons(unstopped: Outcome, stopped: Outcome) -> list[InvalidReason]:
    """V3' check: every predicate that does not depend on a marker value must agree between the
    run without marker stops and the run with them. S_read is deliberately not compared."""
    keys = ("s_state", "s_isolation", "l_others", "l_replacement", "recovered", "terminal")
    same = all(getattr(unstopped, k) == getattr(stopped, k) for k in keys)
    return [] if same else ["determinism"]


def s_read(events: Sequence[MarkerEvent], spec: OracleSpec, crc_ok: CrcOk) -> bool:
    """No accepted read returned an invariant-violating value (5.3), over all return stops."""
    prev: int | None = None
    for e in events:
        if e.marker != spec.return_marker:
            continue
        if e.read is None:
            raise ValueError("return-marker event without a read")
        v = read_verdict(e.read, prev, spec, crc_ok)
        if v.exposed:
            return False
        if v.accepted:
            prev = _seq(e.read, spec)
    return True


def _seq(sample: ReadSample, spec: OracleSpec) -> int:
    return int.from_bytes(sample.copyout[spec.seq_off:spec.seq_off + 4], "little")


def ring_state_ok(events: Sequence[MarkerEvent], horizon_ring: bytes | None,
                  t3_stop: int | None, spec: OracleSpec, crc_ok: CrcOk) -> bool:
    """Ring invariants at the first checkpoint after t3 and at the horizon (S_state, 2.2)."""
    if horizon_ring is None:
        raise ValueError("no horizon read")
    after = [e for e in events if e.ring is not None and t3_stop is not None and e.stop > t3_stop]
    rings = ([after[0].ring] if after and after[0].ring is not None else []) + [horizon_ring]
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
