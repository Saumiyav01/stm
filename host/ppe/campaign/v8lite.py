"""V8-lite (proposal 8.1): seeded bug 1 as the positive control of H1.

Points: every execution by S (the producer, victim priority 4) of one P site, in three builds.

- `f10m-B1c-seeded1`, site `make_rec` (inside the window between the publish of `tail` and the
  write of its slot, FACT-V8SEED): the positive control, on the H1 read path.
- `f10m-B1r-seeded1`, the same site: reported. B1r keeps S's priority while it unwinds
  (FACT-UNWPRIO), so C cannot read in the window there.
- `f10m-B1c` (unseeded), site `push` at the same k: negative control "unseeded build at the same
  points". Its `push` runs under the same lock and S calls it once per record, as `make_rec`.

The second negative control, "seeded build with no fault", is the stop-matched control of every
seeded point (`PointResult.ctl_s_read`). One JSON line per point, as the dry run.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from ppe.campaign.dryrun import PREP_TIMEOUT_S, BuildJob, run_guarded
from ppe.campaign.e1 import (
    S_PRIO,
    Plan,
    PointResult,
    build_ctx,
    inventory_sites,
    measure_copyout_offset,
    victim_hits,
)
from ppe.inject.qemu_replay import golden_run


@dataclass(frozen=True)
class V8Build:
    name: str  # build directory
    config: str
    seeded: bool
    site_func: str  # demangled-name fragment of the injected function

    @property
    def role(self) -> str:
        if not self.seeded:
            return "unseeded"
        return "positive" if self.config == "B1c" else "reported"


BUILDS = (
    V8Build("f10m-B1c-seeded1", "B1c", True, "6seeded8make_rec"),  # FACT-V8SEED
    V8Build("f10m-B1r-seeded1", "B1r", True, "6seeded8make_rec"),  # FACT-V8SEED
    V8Build("f10m-B1c", "B1c", False, "4f10m4push"),
)


def role_of(site_func: str, config: str) -> str:
    """Role of a stored row: seeded rows are the `make_rec` ones."""
    return next(b.role for b in BUILDS if b.site_func in site_func and b.config == config)


def prepare(args: tuple[BuildJob, str]) -> tuple[BuildJob, list[Plan]]:
    """Copy-out offset, golden run, and every S execution of the one P site of `func`."""
    job, func = args
    off = measure_copyout_offset(job.elf, job.so, job.work, PREP_TIMEOUT_S)
    ctx = build_ctx(job.elf, job.so, job.config, job.hog, job.depth, off, job.tool_version)
    sites = [s for s in inventory_sites(job.elf) if func in s.func and s.cls == "P"]
    dec = sites[0].dec if len(sites) == 1 else None
    if dec is None:
        raise ValueError(f"{job.elf}: expected one P site in {func}, found {len(sites)}")
    site = sites[0]
    pcs = sorted({dec} | {m.pc for m in ctx.markers})
    golden = golden_run(job.elf, job.so, pcs, job.work / "golden", PREP_TIMEOUT_S, compact=True)
    hits = victim_hits([site], golden, ctx.markers).get(dec, [])
    return (replace(job, copyout=off, golden_insn=golden[-1].insn),
            [Plan(site, k, p) for k, p in hits if p == S_PRIO])


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build-root", type=Path, default=Path("build/thumbv7em-none-eabihf"))
    ap.add_argument("--plugin", type=Path, default=Path("plugins/memtrace/memtrace.so"))
    ap.add_argument("--out", type=Path, default=Path("scratch/v8lite"))
    ap.add_argument("--tool-version", required=True)
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 2))
    args = ap.parse_args(argv)
    jobs = [(BuildJob(args.build_root / b.name / "f10m.elf", args.plugin, b.config, False,
                      "shallow", args.out / b.name, args.tool_version), b.site_func)
            for b in BUILDS]
    args.out.mkdir(parents=True, exist_ok=True)
    rows: list[str] = []
    other: list[str] = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        planned = list(pool.map(prepare, jobs))
        work = [(job, p, i) for job, plans in planned for i, p in enumerate(plans)]
        for job, plans in planned:
            print(job.work.name, "k =", [p.k for p in plans], file=sys.stderr, flush=True)
        for status, text in pool.map(run_guarded, work):
            if status == "ok":
                rows.append(text)
            else:
                other.append(f"{status} {text}")
                print(status, text, file=sys.stderr)
    (args.out / "points.jsonl").write_text("\n".join(rows) + "\n")
    (args.out / "meta.json").write_text(json.dumps({
        "planned": {job.work.name: [p.k for p in plans] for job, plans in planned},
        "not_run": other}, indent=1) + "\n")
    for job, _ in planned:
        shutil.rmtree(job.work, ignore_errors=True)
    print(f"{len(rows)} points -> {args.out / 'points.jsonl'}")


# ---- the gate and its report (proposal 8.1) ---------------------------------------------------

@dataclass(frozen=True)
class RoleCount:
    points: int
    valid: int
    s_read_flagged: int  # valid points whose injected run has an exposed accepted read
    s_state_false: int
    ctl_flagged: int  # points whose stop-matched control (no fault) has an exposed read
    flagged_k: tuple[int, ...]


def count_role(rows: Sequence[PointResult], role: str) -> RoleCount:
    rs = [r for r in rows if role_of(r.site_func, r.config) == role]
    ok = [r for r in rs if r.omega.validity == "valid"]
    flagged = [r for r in ok if r.omega.s_read is False]
    return RoleCount(len(rs), len(ok), len(flagged), sum(r.omega.s_state is False for r in ok),
                     sum(r.ctl_s_read is False for r in rs), tuple(sorted(r.k for r in flagged)))


def passes(rows: Sequence[PointResult]) -> bool:
    """8.1: bug 1 flagged at >= 1 point by S_read, and no negative control flagged."""
    pos, neg = count_role(rows, "positive"), count_role(rows, "unseeded")
    no_fault = sum(r.ctl_s_read is False for r in rows if role_of(r.site_func, r.config) != "unseeded")
    return pos.s_read_flagged >= 1 and neg.s_read_flagged == 0 and neg.ctl_flagged == 0 \
        and no_fault == 0


def markdown(rows: Sequence[PointResult], not_run: Sequence[str]) -> str:
    L = ["# V8-lite: seeded bug 1 (proposal 8.1)", "",
         ("Bug 1: in `f10m-*-seeded1` the writer publishes `tail` before writing the slot, and "
          "the rollback guard is dropped after the `MutexGuard`, so `tail` is rolled back "
          "without the lock (FACT-V8SEED). Points: every execution by S of the P site of "
          "`make_rec`, inside that window; the unseeded `f10m-B1c` is injected at the P site of "
          "`push` at the same k. Each point is the five-run ADR-004 protocol of the dry run."), "",
         ("Pass rule (8.1): bug 1 flagged at >= 1 point by S_read, and no negative control "
          "flagged. Negative controls: the unseeded build at the same points, and every "
          "seeded point's stop-matched control (same stops, no fault)."), "",
         "| build | role | points | valid | S_read flagged | S_state false | control flagged | flagged k |",
         "|---|---|---|---|---|---|---|---|"]
    for b in BUILDS:
        c = count_role(rows, b.role)
        L.append(f"| {b.name} | {b.role} | {c.points} | {c.valid} | {c.s_read_flagged} | "
                 f"{c.s_state_false} | {c.ctl_flagged} | {list(c.flagged_k) or '-'} |")
    sigs: dict[str, int] = {}
    for r in rows:
        key = f"{role_of(r.site_func, r.config)}: `{r.signature}`"
        sigs[key] = sigs.get(key, 0) + 1
    L += ["", "## Signatures", "", "| role: signature | points |", "|---|---|"]
    L += [f"| {k} | {n} |" for k, n in sorted(sigs.items())]
    L += ["", f"Planned points that did not run (unreachable or harness error): {len(not_run)}"]
    L += [f"- {x[:200]}" for x in not_run]
    L += ["", f"**Result: {'PASS' if passes(rows) else 'FAIL'}**", "",
          ("B1r is reported, not part of the rule: under B1r the faulted S keeps priority 4 "
           "while it unwinds (FACT-UNWPRIO), so the consumer cannot run between the unlock and "
           "the rollback.")]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
