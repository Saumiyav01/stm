"""Rev 8 campaign unit (proposal 3.1, 5.1, 8): one point = five QEMU runs.

For a point (site s, hit k) the runner executes
  Pass 1   injected, no marker stops           (t0..t3 timeline, determinism reference)
  Pass 2   injected, marker stops, ring reads  (the run the verdicts describe, ADR-004)
  Pass 2'  the same again                      (integrity rule c: repeatability)
  Control  stop-matched: same dec stop and the same marker schedule, no diversion
           (without and with marker stops; the reference for L_others and the frame stream)
and emits the outcome tuple Omega (2.2) with the failure signature (2.3), the raw state vector
sigma, the continuation signature kappa and the integrity verdict. An oracle-invalid point is
reported with its reason, never scored.
"""
from __future__ import annotations

import hashlib
import json
import re
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from ppe.campaign.cleanup import CleanupMap, cleanup_map, kappa
from ppe.campaign.point import Mode, PointRun, Sigma, run_point
from ppe.inject.equiv import Tools, find_tools
from ppe.inject.rsp import SP
from ppe.oracle.replay import (
    Marker,
    MarkerGdb,
    Pass2Observer,
    marker_hits,
    run_marker_pass,
    spec_markers,
    t3_marker,
)
from ppe.oracle.ring import U32, ReadSample, count, ring_invariants_ok, u32
from ppe.oracle.spec import OracleSpec
from ppe.oracle.two_pass import (
    interleaving_shift,
    invalid_reasons,
    read_verdicts,
    ring_after_t3,
    ring_state_ok,
)
from ppe.qemu.memtrace import EventKind, TraceRecord
from ppe.scanner.cfg import Binary, load_binary
from ppe.scanner.inventory import SiteRec, scan_inventory
from ppe.schemas.models import InvalidReason, Omega, Terminal

CRC_COVERED = 20  # firmware/src/f10m.rs: crc over seq and payload[4]
REC_SIZE = 24
BLOCKED_FACTOR = 2  # L_others tolerance, as in oracle/classify.py (pilot/P05)
K_FRAMES = 10  # proposal 2.2: K consecutive periods
LOG_MARKERS = ("s_entry", "s_ckpt")  # logged, never stopped at
VICTIM_PRIOS = (4, 5)  # S and C (proposal 4.2); main (0) and the hog (7) never touch O1
S_PRIO = 4
C_PRIO = 5
# The task that executes each marker (FACT-MKTASK, ADR-006). t3 is the only marker of the
# victim's unwind and forms its own group: under B1c the replacement S' runs S's markers
# concurrently with that unwind, so t3 is not ordered against them.
MARKER_TASK = {"s_entry": "S", "s_ckpt": "S", "o1_read_entry": "C", "o1_read_return": "C",
               "o1_ckpt": "C", "t3": "unwind"}  # FACT-MKTASK


def task_of(victim_prio: int) -> dict[str, str]:
    """Marker name -> task group (FACT-MKTASK). The same for both victims: kept as a function
    of the point so a later firmware can differ."""
    if victim_prio not in VICTIM_PRIOS:
        raise ValueError(f"victim priority {victim_prio} is neither S nor C")
    return dict(MARKER_TASK)  # FACT-MKTASK
FRAME = re.compile(r"^F (\d+) ([0-9a-f]{8}) ([0-9a-f]{8})$", re.MULTILINE)  # FACT-F10M
FIELDS = ("victim_prio", "victim_state", "victim_inherited", "nested_drop_cnt", "unwind_pending",
          "o1_owner", "ring_count", "head_slot", "tail_slot")  # fixed tie-break order (3.3)


def crc_ok(raw: bytes) -> bool:
    return zlib.crc32(raw[:CRC_COVERED]) == u32(raw, CRC_COVERED)


def f10m_spec(elf: Path, copyout_sp_off: int) -> OracleSpec:
    """Same ring layout as the calibration firmware (`#[repr(C)] Ring`/`Rec`, proposal 4.1)."""
    from ppe.oracle.calib import ring_offset
    return OracleSpec(
        o1_symbol="O1", ring_off=ring_offset(elf), head_off=0, tail_off=4, slots_off=8,
        n_slots=16, rec_size=REC_SIZE, seq_off=0, crc_off=CRC_COVERED,
        copyout_sp_off=copyout_sp_off, entry_marker="o1_read_entry",
        return_marker="o1_read_return", checkpoint_markers=("o1_ckpt",))


# ---- plan: which (site, k) points exist ---------------------------------------------------

@dataclass(frozen=True)
class Plan:
    site: SiteRec
    k: int  # absolute hit index of dec
    victim_prio: int


def v2p_covered(s: SiteRec) -> bool:
    """The injection rule of this site was validated by gate V2' (P, Pd via svc; X, E via call)."""
    return s.via == ("svc" if s.cls in ("P", "Pd") else "call")


HANDLER_CODE = ("hopter9interrupt", "more_stack", "wake_expired_tasks")  # FACT-XPSR: handler-mode functions


def victim_hits(sites: Sequence[SiteRec], golden: Sequence[TraceRecord],
                markers: Sequence[Marker]) -> dict[int, list[tuple[int, int]]]:
    """Census from the unstopped golden trace, no debugger: for each `dec`, every execution as
    (k, victim priority), k counted over all executions. A context-switch segment (between two
    CTX_STORE events) belongs to the consumer when it executes `o1_read_entry`, to the producer
    when it executes `s_ckpt`; executions in a segment with neither (or both) are left out. The
    point run then checks task and mode at the stop (`NotVictim`), so a wrong label costs a point,
    never a wrong verdict."""
    by = {m.name: m.pc for m in markers}
    seg = 0
    marks: dict[int, set[int]] = {}
    sites_at: dict[int, list[tuple[int, int]]] = {}
    want = {s.dec for s in sites if s.dec is not None}
    for r in golden:
        if r.kind is EventKind.CTX_STORE:
            seg += 1
        elif r.kind is EventKind.SITE:
            if r.pc == by["o1_read_entry"]:
                marks.setdefault(seg, set()).add(C_PRIO)
            elif r.pc == by["s_ckpt"]:
                marks.setdefault(seg, set()).add(S_PRIO)
            if r.pc in want:
                sites_at.setdefault(r.pc, []).append((seg, len(sites_at.get(r.pc, [])) + 1))
    seg_prio = {g: next(iter(v)) for g, v in marks.items() if len(v) == 1}
    return {pc: [(k, seg_prio[g]) for g, k in hs if g in seg_prio] for pc, hs in sites_at.items()}


def plan_points(sites: Sequence[SiteRec], golden: Sequence[TraceRecord],
                markers: Sequence[Marker]) -> list[Plan]:
    """The first thread-mode execution of each `dec` per victim task (`victim_hits`).
    Handler-mode functions are skipped by name."""
    hits = victim_hits(sites, golden, markers)
    out: list[Plan] = []
    for s in sorted(sites, key=lambda x: (x.dec or 0, x.addr)):
        if s.dec is None or any(h in s.func for h in HANDLER_CODE):
            continue
        firsts: dict[int, int] = {}
        for k, p in hits.get(s.dec, []):
            firsts.setdefault(p, k)
        out += [Plan(s, k, p) for p, k in sorted(firsts.items())]
    return out


# ---- predicates ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Preds:
    s_state: bool
    l_others: bool
    l_repl: bool | None
    r: bool | None
    s_iso: bool
    t: Terminal
    first_violation: str  # object.field of the first violated invariant, "" if none


def frames_of(run: PointRun) -> list[str]:
    return [m.group(0) for m in FRAME.finditer(run.qemu_log)]


def progress(trace: Sequence[TraceRecord], by: dict[str, Marker], victim_prio: int) -> list[int]:
    """Icounts at which the non-victim task made progress: the consumer's checkpoint marker when
    the victim is S, S's per-period marker when the victim is C."""
    return marker_hits(trace, by["o1_ckpt" if victim_prio == S_PRIO else "s_ckpt"])


def _violation(ring: bytes, spec: OracleSpec) -> str:
    head, tail = u32(ring, spec.head_off), u32(ring, spec.tail_off)
    if count(head, tail) > spec.n_slots:
        return "O1.tail"
    prev: int | None = None
    for i in range(count(head, tail)):
        at = spec.slots_off + (((head + i) & U32) % spec.n_slots) * spec.rec_size
        rec = ring[at:at + spec.rec_size]
        if not crc_ok(rec):
            return "O1.slot.crc"
        seq = u32(rec, spec.seq_off)
        if prev is not None and seq != (prev + 1) & U32:
            return "O1.slot.seq"
        prev = seq
    return ""


def preds(run: PointRun, ctl: PointRun, markers: Sequence[Marker], spec: OracleSpec, config: str,
          victim_prio: int) -> Preds:
    """Marker-independent predicates of one run against its stop-matched control (2.2)."""
    by = {m.name: m for m in markers}
    ring = run.horizon_ring
    if ring is None:
        raise ValueError("no horizon read")
    ring_ok = ring_invariants_ok(ring, spec, crc_ok)
    s_state = run.o1_owner_word == 0 and ring_ok
    bad = "O1.owner" if run.o1_owner_word != 0 else ("" if ring_ok else _violation(ring, spec))
    mine = progress(run.trace, by, victim_prio)
    ref = progress(ctl.trace, by, victim_prio)
    gap = max((b - a for a, b in pairwise(mine)), default=0)
    ref_gap = max((b - a for a, b in pairwise(ref)), default=0)
    l_others = len(mine) >= len(ref) and gap <= BLOCKED_FACTOR * ref_gap
    fr, fc = frames_of(run), frames_of(ctl)
    s_iso = all(a == b for a, b in zip(fr, fc, strict=False)) and len(fr) <= len(fc)
    t3 = by.get("t3")
    unwound = any(r.kind is EventKind.UNWIND_ENTRY for r in run.trace)
    terminal: Terminal = "T0a" if not unwound else ("hang" if run.timed_out else "none")
    l_repl: bool | None = None
    r: bool | None = None
    if config != "B0" and victim_prio == S_PRIO:  # only S is restartable (4.2)
        entries = marker_hits(run.trace, by["s_entry"])
        t3_at = marker_hits(run.trace, t3)[-1] if t3 and marker_hits(run.trace, t3) else None
        l_repl = t3_at is not None and any(i > t3_at for i in entries)
        r = (terminal == "none" and s_state and l_repl and len(fr) == len(fc)
             and fr[-K_FRAMES:] == fc[-K_FRAMES:] and len(fr) >= K_FRAMES)
    return Preds(s_state, l_others, l_repl, r, s_iso, terminal, bad)


MARKER_FREE = ("s_state", "l_others", "l_repl", "r", "s_iso", "t")


def determinism(a: Preds, b: Preds) -> list[InvalidReason]:
    """Rule (d): a predicate that does not read marker values must agree with and without stops."""
    return ["determinism"] if any(getattr(a, k) != getattr(b, k) for k in MARKER_FREE) else []


# ---- one point ----------------------------------------------------------------------------

class PointResult(BaseModel):
    """One row of the dry-run dataset."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    build_id: str
    config: str
    hog: bool
    depth: str
    site_func: str
    site_offset: int
    site_cls: str
    in_drop: bool
    via: str
    v2p_covered: bool
    dec: int
    k: int
    victim_prio: int
    omega: Omega
    first_violation: str
    signature: str
    timeline: dict[str, int | None]  # Pass-2 icounts: t0 (dec stop, from control), t1, t3, s_prime_entry, c_reads
    sigma: dict[str, int | str | None]
    kappa: list[list[str]]
    wall_s: float
    # S_read over the stop-matched control's reads: the "same build, no fault" negative control
    # of V8-lite (8.1). None in rows written before it was recorded.
    ctl_s_read: bool | None = None
    # The Pass-2 stops changed the cross-task marker interleaving (ADR-006): measured, not a
    # validity rule. None when the marker counts differ or in rows written before ADR-006.
    interleave_shift: bool | None = None


def signature(o: Omega, first: str) -> str:
    """sig(r) = ({violated predicates}, first violating object.field, T, L_others, L_repl) (2.3)."""
    if o.validity != "valid":
        return "invalid:" + "+".join(o.invalid_reasons)
    violated = [n for n, v in (("S_state", o.s_state), ("S_read", o.s_read), ("S_iso", o.s_iso),
                               ("L_others", o.l_others), ("L_repl", o.l_repl), ("R", o.r))
                if v is False]
    return json.dumps([sorted(violated), first, o.t, o.l_others, o.l_repl])


def sigma_fields(s: Sigma) -> dict[str, int | str | None]:
    """The raw sigma fields the abstraction may split on (3.3), derived from addressable words."""
    n = count(s.ring_head, s.ring_tail)
    return {"victim_prio": s.victim_prio, "victim_state": s.victim_state,
            "victim_inherited": s.victim_inherited, "nested_drop_cnt": s.nested_drop_cnt,
            "unwind_pending": s.unwind_pending, "o1_owner": s.o1_owner, "ring_count": n,
            "head_slot": s.ring_head & 15, "tail_slot": s.ring_tail & 15,
            "victim_unwinding": int(s.victim_unwinding)}


@dataclass(frozen=True)
class BuildCtx:
    t: Tools
    b: Binary
    spec: OracleSpec
    cm: CleanupMap
    markers: list[Marker]  # symbol markers + log-only; t3 is added per run
    o1: int
    config: str
    hog: bool
    depth: str
    build_id: str
    tool_version: str


def build_ctx(elf: Path, so: Path, config: str, hog: bool, depth: str, copyout_sp_off: int,
              tool_version: str) -> BuildCtx:
    t = find_tools(elf, so)
    spec = f10m_spec(elf, copyout_sp_off)
    return BuildCtx(t, load_binary(elf), spec, cleanup_map(elf),
                    spec_markers(spec, t.syms, LOG_MARKERS), t.syms["O1"], config, hog, depth,
                    hashlib.sha256(elf.read_bytes()).hexdigest(), tool_version)


def _observer(ctx: BuildCtx, markers: Sequence[Marker]) -> Pass2Observer:
    return Pass2Observer(ctx.spec, list(markers), ctx.o1 + ctx.spec.ring_off)


def run_plan(ctx: BuildCtx, plan: Plan, workdir: Path, horizon_s: float,
             horizon_insn: int) -> PointResult:
    s, k = plan.site, plan.k
    extra = [m.pc for m in ctx.markers]

    def go(mode: Mode, stops: Sequence[Marker], tag: str) -> PointRun:
        return run_point(ctx.t, ctx.b, s, k, plan.victim_prio, mode, _observer(ctx, stops), ctx.o1, extra,
                         workdir / tag, horizon_s, horizon_insn)

    p1 = go("inject", [], "p1")
    t3 = t3_marker(p1.trace)
    markers = [*ctx.markers, *([t3] if t3 else [])]
    stops = [m for m in markers if m.stop]
    obs2 = _observer(ctx, markers)
    p2 = run_point(ctx.t, ctx.b, s, k, plan.victim_prio, "inject", obs2, ctx.o1, extra, workdir / "p2", horizon_s,
                    horizon_insn)
    p2b = go("inject", markers, "p2b")
    c1 = go("control", [], "c1")
    obs_c2 = _observer(ctx, [m for m in ctx.markers if m.stop])
    c2 = run_point(ctx.t, ctx.b, s, k, plan.victim_prio, "control", obs_c2, ctx.o1, extra,
                   workdir / "c2", horizon_s, horizon_insn)
    ctl_s_read = not any(v.exposed for v in read_verdicts(obs_c2.events, ctx.spec, crc_ok))
    del stops
    sigma = p2.sigma
    reasons = invalid_reasons(markers, obs2.events, p1.trace, p2.trace, p2b.trace,
                              p2.horizon_ring is not None, task_of(plan.victim_prio))
    shift = (None if "marker-count" in reasons
             else interleaving_shift(markers, p1.trace, p2.trace))
    pr1 = preds(p1, c1, markers, ctx.spec, ctx.config, plan.victim_prio)
    pr2 = preds(p2, c2, markers, ctx.spec, ctx.config, plan.victim_prio)
    reasons += determinism(pr1, pr2)
    first = pr2.first_violation
    if reasons:
        omega = Omega(build_id=ctx.build_id, tool_version=ctx.tool_version, s_state=None, s_read=None, s_iso=None, l_others=None, l_repl=None, d_out=None,
                      m_dl=None, r=None, t=pr2.t, validity="oracle-invalid",
                      invalid_reasons=list(dict.fromkeys(reasons)))
    else:
        verdicts = read_verdicts(obs2.events, ctx.spec, crc_ok)
        s_read = not any(v.exposed for v in verdicts)
        if not s_read:
            first = first or "O1.copyout"
        after = ring_after_t3(obs2.events, markers, p2.trace)
        ring_ok = p2.horizon_ring is not None and ring_state_ok(after, p2.horizon_ring, ctx.spec,
                                                                crc_ok)
        s_state = pr2.s_state and ring_ok
        if not ring_ok and not first:
            first = "O1.ring@t3"
        omega = Omega(build_id=ctx.build_id, tool_version=ctx.tool_version, s_state=s_state, s_read=s_read, s_iso=pr2.s_iso, l_others=pr2.l_others,
                      l_repl=pr2.l_repl, d_out=None, m_dl=None,
                      r=None if pr2.r is None else pr2.r and s_state and s_read, t=pr2.t,
                      validity="valid", invalid_reasons=[])
    kap = [[name, *drops] for name, drops, _ in kappa(ctx.cm, sigma.frames)]
    return PointResult(
        build_id=ctx.build_id, config=ctx.config, hog=ctx.hog, depth=ctx.depth,
        site_func=s.func, site_offset=s.offset, site_cls=s.cls, in_drop=s.in_drop, via=s.via,
        v2p_covered=v2p_covered(s), dec=s.dec or 0, k=k, victim_prio=plan.victim_prio,
        omega=omega, first_violation=first, signature=signature(omega, first),
        timeline=timeline(p2.trace, markers), sigma=sigma_fields(sigma), kappa=kap,
        wall_s=sum(r.wall_s for r in (p1, p2, p2b, c1, c2)), ctl_s_read=ctl_s_read,
        interleave_shift=shift)


def timeline(trace: Sequence[TraceRecord], markers: Sequence[Marker]) -> dict[str, int | None]:
    """t1 (unwinder entry), t3 (last SVC 253), the replacement's entry (the `s_entry` hit after
    t1) and the number of consumer reads that began between that entry and t3 (4.2 schedule check).
    All in the instruction count of the Pass-2 run, the run the verdicts describe."""
    by = {m.name: m for m in markers}
    t1 = next((r.insn for r in trace if r.kind is EventKind.UNWIND_ENTRY), None)
    t3 = marker_hits(trace, by["t3"])[-1] if "t3" in by and marker_hits(trace, by["t3"]) else None
    entry = next((i for i in marker_hits(trace, by["s_entry"]) if t1 is not None and i > t1), None)
    reads = None
    if entry is not None and t3 is not None:
        reads = sum(1 for i in marker_hits(trace, by["o1_read_entry"]) if entry < i < t3)
    return {"t1": t1, "t3": t3, "s_prime_entry": entry, "c_reads": reads}


def inventory_sites(elf: Path) -> list[SiteRec]:
    return [s for s in scan_inventory(elf).sites if s.dec is not None]


class _OffsetProbe(Pass2Observer):
    """Measures `r0 - SP` at `o1_read_return`: the copy-out buffer's SP-relative address."""

    offsets: list[int]

    def _read(self, gdb: MarkerGdb, m: Marker) -> tuple[ReadSample | None, bytes | None]:
        if m.name == self.spec.return_marker:
            self.offsets.append(gdb.read_reg(0) - gdb.read_reg(SP))
        return None, None


def measure_copyout_offset(elf: Path, so: Path, workdir: Path, horizon_s: float) -> int:
    """The one SP offset every golden read of the reader agrees on (proposal 5.1)."""
    t = find_tools(elf, so)
    spec = f10m_spec(elf, 0)
    ms = spec_markers(spec, t.syms, LOG_MARKERS)
    obs = _OffsetProbe(spec, ms, t.syms["O1"] + spec.ring_off)
    obs.offsets = []
    run_marker_pass(elf, so, [m.pc for m in ms], obs, workdir / "offset", horizon_s)
    if not obs.offsets or len(set(obs.offsets)) != 1 or obs.offsets[0] < 0:
        raise ValueError(f"copy-out offset not constant or negative: {sorted(set(obs.offsets))}")
    return obs.offsets[0]
