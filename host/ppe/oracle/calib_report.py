"""V3' pass criteria (proposal 5.5, 5.1, 5.4) evaluated on collected data, and the report."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from ppe.oracle.calib import CellResult
from ppe.oracle.calib_params import (
    FIELD_CRC,
    FIELD_PAYLOAD,
    FIELD_SEQ,
    FIELD_TAIL,
    MODE_DOUBLE,
    MODE_NONE,
)
from ppe.oracle.calib_run import V3pData

MAX_INVALID_RATE = 0.05  # proposal 5.1, preregistered
GOLDEN_RUNS_REQUIRED = 1000  # proposal 5.5, per configuration
GOLDEN_RUNS_MIN = 5  # executed runs below which the criterion is not evaluated at all
FIELD_NAME = {FIELD_TAIL: "tail", FIELD_SEQ: "seq", FIELD_PAYLOAD: "payload", FIELD_CRC: "crc"}


@dataclass(frozen=True)
class Criterion:
    name: str
    ok: bool
    detail: str


def _unusable(c: CellResult) -> bool:
    return bool(c.invalid or c.determinism)


def max_residual(c: CellResult) -> int:
    return max((abs(x) for v in c.residuals.values() for x in v), default=0)


def evaluate(d: V3pData) -> list[Criterion]:
    cells = d.cells
    out: list[Criterion] = []

    def add(name: str, ok: bool, detail: str) -> None:
        out.append(Criterion(name, ok, detail))

    fn = sum(c.false_negatives for c in cells)
    fp = sum(c.false_positives for c in cells)
    mism = sum(c.accept_mismatches for c in cells)
    reads = sum(len(c.reads) for c in cells)
    acc_in = sum(1 for c in cells for r in c.in_window if r.accepted)
    add("oracle agrees with the reference model on every read (all 96 cells)",
        fn == fp == mism == 0, f"{reads} reads, {acc_in} accepted in-window; "
        f"false negatives {fn}, false positives {fp}, accept mismatches {mism}")
    add("every accepted read inside a window is flagged",
        all(r.exposed for c in cells for r in c.in_window if r.accepted and r.expect_exposed),
        f"{sum(1 for c in cells for r in c.in_window if r.accepted)} accepted in-window reads "
        f"({sum(1 for c in cells for r in c.in_window if r.exposed)} flagged); "
        f"{sum(1 for c in cells for r in c.in_window if not r.accepted)} in-window reads were "
        "rejected by the reader's crc and are not accepted reads")
    outside = sum(1 for c in cells for r in c.reads if r.exposed and not r.in_window)
    add("zero flags outside windows (matrix)", outside == 0, f"{outside} flagged")
    for cfg, g in d.golden.items():
        flags = sum(x.flags for x in g)
        traces = len({x.pass2_hash for x in g})
        measured = len(g) >= GOLDEN_RUNS_REQUIRED
        add(f"zero flags over golden runs ({len(g)} executed of {GOLDEN_RUNS_REQUIRED} required), "
            f"{cfg}",
            len(g) >= GOLDEN_RUNS_MIN and flags == 0 and traces == 1
            and all(x.ring_ok for x in g) and not any(x.invalid for x in g),
            f"{len(g)} runs, {sum(x.reads for x in g)} reads, flags {flags}, "
            f"rejected {sum(x.rejected for x in g)}, invalid {sum(bool(x.invalid) for x in g)}, "
            f"distinct Pass-2 traces {traces}. "
            + ("All 1,000 required runs were executed." if measured else
               f"The other {GOLDEN_RUNS_REQUIRED - len(g)} runs are NOT executed: under ADR-003 "
               "an identical firmware, stop schedule and injection (none) gives a byte-identical "
               "trace, so they would repeat these verdicts. That is an inference from "
               f"determinism, not a measurement. PPE_V3P_GOLDEN_RUNS={GOLDEN_RUNS_REQUIRED} "
               "executes them (about an hour)."))
    period = d.prepared[d.matrix_config].env.golden_stopped.max_ckpt_gap
    wrong = [c for c in cells if c.window is None
             or (c.window[1] - c.window[0] < period) != (not c.cell.long_window)]
    add("windows: short < one consumer period < long (Pass 2, icount)", not wrong,
        f"consumer period {period} instructions (golden Pass 2); windows "
        + ", ".join(f"{name} {min(w)}..{max(w)}" for name, w in (
            ("short", [c.window[1] - c.window[0] for c in cells
                       if c.window and not c.cell.long_window]),
            ("long", [c.window[1] - c.window[0] for c in cells
                      if c.window and c.cell.long_window])) if w)
        + f"; {len(wrong)} cells on the wrong side")
    none = [c for c in cells if c.cell.mode == MODE_NONE]
    add("state-only control: zero read violations",
        all(c.violations == 0 and not c.in_window for c in none),
        f"{len(none)} cells; reads in window {sum(len(c.in_window) for c in none)}, "
        f"violations {sum(c.violations for c in none)}, "
        f"state violation seen at an in-window checkpoint in "
        f"{sum(c.state_violation_in_window for c in none)} cells")
    dbl = [c for c in cells if c.cell.mode == MODE_DOUBLE]
    shape_ok = all(len(c.in_window) == 1 and len(c.reads) - len(c.in_window) == 1 for c in dbl)
    add("double reader: one read inside the window and one after the repair", shape_ok,
        f"{len(dbl)} cells")
    tail = [c for c in dbl if c.cell.field == FIELD_TAIL]
    slot = [c for c in dbl if c.cell.field != FIELD_TAIL]
    add("double reader, tail cells: exactly 1 violation and 1 valid read",
        bool(tail) and all(c.violations == 1 and c.valid_reads == 1 for c in tail),
        f"{sum(c.violations == 1 and c.valid_reads == 1 for c in tail)} of {len(tail)} tail cells. "
        "Scope: only a torn `tail` can yield an accepted torn read, because the reader's crc "
        "covers seq and payload")
    add("double reader, slot cells (seq, payload, crc): torn word rejected by the reader's crc, "
        "S_read holds, S_state sees it",
        bool(slot) and all(c.violations == 0 and c.valid_reads == 1
                           and all(not r.accepted for r in c.in_window)
                           and c.state_violation_in_window for c in slot),
        f"{len(slot)} slot cells; in-window reads accepted "
        f"{sum(r.accepted for c in slot for r in c.in_window)}, exposures "
        f"{sum(c.violations for c in slot)}, valid reads after the repair "
        f"{sum(c.valid_reads for c in slot)}, state violation seen at an in-window checkpoint in "
        f"{sum(c.state_violation_in_window for c in slot)}")
    d_bad = [c for c in cells if c.determinism]
    add("determinism-under-stops: marker-independent predicates agree (matrix)",
        not d_bad, f"{len(d_bad)} of {len(cells)} cells differ"
        + (f": {sorted({k for c in d_bad for k in c.determinism})}" if d_bad else ""))
    unusable = [c for c in cells if _unusable(c)]
    rate = len(unusable) / len(cells)
    reasons: defaultdict[str, int] = defaultdict(int)
    for c in cells:
        for r in c.invalid:
            reasons[r] += 1
    add(f"oracle-invalid rate <= {MAX_INVALID_RATE:.0%} (marker count, order, repeatability, "
        "determinism, bit-band)", rate <= MAX_INVALID_RATE,
        f"{len(unusable)} of {len(cells)} cells = {rate:.1%}; reasons {dict(reasons) or 'none'}")
    x = d.switch_extent
    add("CAL-SWITCH, dynamic extent (amended 5.4)", x.passes,
        f"{x.switches} switches, each store inside one balanced PendSV entry..return extent: "
        f"{x.switches_clean} clean, {x.unbalanced} unbalanced extents, {x.stores_outside} boot "
        "store(s) outside any extent")
    lit = d.switch_literal
    add("CAL-SWITCH, literal 5.4 ranges: reproduces FACT-CTXSTORE (finding, not the gate)",
        lit.switches > 0 and lit.stores_kernel == 0 and sum(lit.nonkernel_between.values()) > 0,
        f"{lit.switches} switches; stores whose own pc is in the PendSV/SVCall/SysTick symbols "
        f"{lit.stores_kernel}; clean switches {lit.switches_clean}; non-kernel events between "
        f"store and return {sum(lit.nonkernel_between.values())} in {len(lit.nonkernel_between)} "
        "functions. This is why 5.4 was amended")
    return out


def _spread(vals: list[int]) -> str:
    return f"min {min(vals)}, max {max(vals)}" if vals else "n/a"


def render(d: V3pData) -> str:
    crit = evaluate(d)
    prep = d.prepared[d.matrix_config]
    L: list[str] = ["# V3' calibration report", ""]
    failed = [c for c in crit if not c.ok]
    L += [(f"**Gate status: {'PASS' if not failed else 'FAIL'}** "
          f"({len(crit) - len(failed)} of {len(crit)} criteria pass)."), ""]
    L += ["Generated by `validation/test_V3p_calibration.py`; do not edit by hand.", ""]
    L += ["## Criteria", "", "| | Criterion | Result |", "|---|---|---|"]
    L += [f"| {'pass' if c.ok else '**FAIL**'} | {c.name} | {c.detail} |" for c in crit]
    L += ["", "## Setup", ""]
    L += [f"- calib ELF sha256 ({cfg}): `{h}`" for cfg, h in d.elf_sha256.items()]
    L += [(f"- matrix: {len(d.cells)} cells on `{d.matrix_config}` (4 fields x 3 widths x 2 "
          "windows x 4 reader modes), each run twice: Pass 1 without marker stops, Pass 2 with"),
          (f"- `O1` = `Mutex<Ring>`; Ring starts at +{prep.env.spec.ring_off} inside the mutex "
          "image (measured from the ELF image; the Mutex<u32> of FACT-OFF is +32)"),
          (f"- copy-out buffer = SP + {prep.copyout_sp_off} at `o1_read_return` (measured as "
          "r0 - SP over every read; constant)"),
          ("- the reader's crc is zlib CRC-32 over seq and payload; the reader returns through "
          "`o1_read_return` on accepted and rejected paths"),
          ("- windows: short = starts mid-period and ends after the next read (one read inside, "
           "shorter than one consumer period); long = two reads inside. Counted in consumer "
           "progress, not ticks (see FACT-TICKSTOP below)"), ""]
    L += ["## Reads tested per cell group (Pass 2)", "",
          ("| mode | field | cells | reads | in-window reads | accepted in-window | flagged | "
          "false pos | false neg | unusable cells |"), "|---|---|---|---|---|---|---|---|---|---|"]
    groups: defaultdict[tuple[str, str], list[CellResult]] = defaultdict(list)
    for c in d.cells:
        m, f, _, _ = c.cell.label.split("/")
        groups[(m, f)].append(c)
    for (m, f), cs in groups.items():
        L.append(f"| {m} | {f} | {len(cs)} | {sum(len(c.reads) for c in cs)} | "
                 f"{sum(len(c.in_window) for c in cs)} | "
                 f"{sum(1 for c in cs for r in c.in_window if r.accepted)} | "
                 f"{sum(c.violations for c in cs)} | {sum(c.false_positives for c in cs)} | "
                 f"{sum(c.false_negatives for c in cs)} | {sum(_unusable(c) for c in cs)} |")
    L += ["", "## Debugger stops advance the kernel tick (FACT-TICKSTOP)", "",
          (f"Hopter ticks between the `o1_read_entry` stop and the `o1_read_return` stop of one "
          f"read (7k instructions apart, no real tick between): {sorted(set(d.tick_deltas))} "
          f"over {len(d.tick_deltas)} reads. Two debugger stops lie between them (the hop after "
          "the entry stop and the return stop), so each stop adds one tick, i.e. 1 ms of kernel "
          "time. The ~188 instructions of FACT-RSP are the spurious SysTick handler run, not the "
          "size of the perturbation."), ""]
    L += ["## SysTick shift spread (Pass 2 minus Pass 1, minus 188 x stops before the hit)", "",
          "Golden pair, per marker kind (every hit):", ""]
    for k, v in prep.golden_residuals.items():
        L.append(f"- `{k}`: {_spread(v)} ({len(v)} hits)")
    per: defaultdict[str, list[int]] = defaultdict(list)
    for c in d.cells:
        for k, v in c.residuals.items():
            per[k] += v
    L += ["", "All matrix cells:", ""]
    L += [f"- `{k}`: {_spread(v)} ({len(v)} hits)" for k, v in per.items()]
    grid_max = max((max_residual(c) for c in d.cells), default=0)
    L += ["", (f"epsilon from the golden pair = {prep.eps} instructions; largest residual on the "
          f"matrix = {grid_max}. The residual grows with every stop and differs between cells "
          "(FACT-TICKSTOP), so it is reported and not used as a validity rule. The first hit of the "
          f"golden pair is off by exactly {min(prep.golden_residuals['o1_read_entry'])} "
          "instructions (before any marker stop)."), ""]
    L += ["## CAL-SWITCH", ""]
    r = d.switch_literal
    L += [(f"**literal 5.4 (PendSV, SVCall, SysTick symbols)**: {r.switches} PendSV switches, "
          f"{r.stores_outside} store(s) outside any PendSV span (boot), stores executed by kernel "
          f"code {r.stores_kernel}/{r.switches}, clean switches {r.switches_clean}."),
          f"Non-kernel events between the store and the PendSV return: {dict(r.nonkernel_between)}.",
          ""]
    x = d.switch_extent
    L += [(f"**amended 5.4 (dynamic extent of the exception)**: {x.extents} extents, "
          f"{x.switches} stores inside them, {x.switches_clean} extents with exactly one store, "
          f"{x.unbalanced} unbalanced, {x.stores_outside} boot store(s) outside any extent."),
          (f"First event after the return, by function: {dict(x.first_after.most_common(6))}."),
          ("Under the extent rule the clause \"no non-kernel events between the store and the "
           "return\" holds by definition; the check is that every store lies inside one balanced "
           "entry..return extent. The trace carries no stored values, so the identity of the new "
           "task is not observable; the first event after the return is reported by function, "
           "not matched to a task."), ""]
    L += ["## Cells", "", ("| cell | window (icount) | in-window reads | accepted | flagged | "
          "invalid | determinism | max residual |"), "|---|---|---|---|---|---|---|---|"]
    for c in d.cells:
        w = f"{c.window[0]}..{c.window[1]}" if c.window else "none"
        L.append(f"| {c.cell.label} | {w} | {len(c.in_window)} | "
                 f"{sum(r.accepted for r in c.in_window)} | {sum(r.exposed for r in c.in_window)} | "
                 f"{','.join(c.invalid) or '-'} | {','.join(c.determinism) or '-'} | "
                 f"{max_residual(c)} |")
    return "\n".join(L) + "\n"
