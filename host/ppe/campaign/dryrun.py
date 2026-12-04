"""E1 dry run on f10m (proposal 9, phase P8c): every build, every reachable (site, first hit of
each victim task), five runs per point (`ppe.campaign.e1`). One JSON line per point."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

from ppe.campaign.e1 import (
    BuildCtx,
    Plan,
    PointResult,
    build_ctx,
    inventory_sites,
    measure_copyout_offset,
    plan_points,
    run_plan,
)
from ppe.campaign.point import NotVictim, PointNotReached
from ppe.inject.qemu_replay import golden_run

NAME = re.compile(r"^f10m-(B0|B1r|B1c)(-hog)?(-deep)?$")
# ADR-005: a run that does not exit ends at a guest-time horizon, HANG_FACTOR times the golden
# run's instruction count; HORIZON_S is only a wall-clock crash guard (a WallGuard is a harness
# error, never a verdict)
HANG_FACTOR = 2
HORIZON_S = 600.0
# preparation runs must finish (rc 0); this only guards against a hang, and twelve of them share
# the host at once (15 s alone, over 90 s together)
PREP_TIMEOUT_S = 600.0


@dataclass(frozen=True)
class BuildJob:
    elf: Path
    so: Path
    config: str
    hog: bool
    depth: str
    work: Path
    tool_version: str
    copyout: int = 0  # SP offset of the reader's copy-out buffer, measured by `prepare`
    golden_insn: int = 0  # instructions of the golden run (last trace record), from `prepare`


def cell_of(d: Path) -> tuple[str, bool, str]:
    m = NAME.match(d.name)
    if m is None:
        raise ValueError(f"{d}: not an f10m build directory")
    return m.group(1), m.group(2) is not None, "deep" if m.group(3) else "shallow"


def builds(root: Path) -> list[Path]:
    order = {"B0": 0, "B1r": 1, "B1c": 2}
    # the twelve E1 builds only (NAME); f10m-*-seeded1 (V8-lite) is not part of the matrix
    ds = [d for d in root.glob("f10m-*") if NAME.match(d.name) and (d / "f10m.elf").is_file()]
    return sorted(ds, key=lambda d: (order[cell_of(d)[0]], cell_of(d)[1], cell_of(d)[2]))


def prepare(job: BuildJob) -> tuple[BuildJob, list[Plan]]:
    """Copy-out offset, golden run, census: the points of this build."""
    off = measure_copyout_offset(job.elf, job.so, job.work, PREP_TIMEOUT_S)
    ctx = build_ctx(job.elf, job.so, job.config, job.hog, job.depth, off, job.tool_version)
    sites = inventory_sites(job.elf)
    pcs = sorted({s.dec for s in sites if s.dec} | {m.pc for m in ctx.markers})
    golden = golden_run(job.elf, job.so, pcs, job.work / "golden", PREP_TIMEOUT_S, compact=True)
    return (replace(job, copyout=off, golden_insn=golden[-1].insn),
            plan_points(sites, golden, ctx.markers))


@cache
def _ctx(job: BuildJob) -> BuildCtx:
    return build_ctx(job.elf, job.so, job.config, job.hog, job.depth, job.copyout,
                     job.tool_version)


def run_one(args: tuple[BuildJob, Plan, int]) -> tuple[str, str]:
    job, plan, n = args
    ctx = _ctx(job)
    try:
        if job.golden_insn <= 0:
            raise ValueError("no golden instruction count: run `prepare` first")
        r = run_plan(ctx, plan, job.work / f"pt{n:04d}", HORIZON_S, HANG_FACTOR * job.golden_insn)
        shutil.rmtree(job.work / f"pt{n:04d}")
    except (PointNotReached, NotVictim) as e:
        return "unreachable", f"{job.config} {plan.site.func}+{plan.site.offset}: {e}"
    return "ok", r.model_dump_json()


def run_guarded(args: tuple[BuildJob, Plan, int]) -> tuple[str, str]:
    """An unexpected failure of one point is reported and counted, never fatal to the run."""
    try:
        return run_one(args)
    except Exception as e:  # noqa: BLE001
        job, plan, _ = args
        return "error", f"{job.config} {plan.site.func}+{plan.site.offset}: {type(e).__name__}: {e}"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build-root", type=Path, default=Path("build/thumbv7em-none-eabihf"))
    ap.add_argument("--plugin", type=Path, default=Path("plugins/memtrace/memtrace.so"))
    ap.add_argument("--out", type=Path, default=Path("scratch/dryrun"))
    ap.add_argument("--tool-version", required=True)
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 2))
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="at most N points per build (0 = all)")
    args = ap.parse_args(argv)
    jobs = []
    for d in builds(args.build_root):
        cfg, hog, depth = cell_of(d)
        jobs.append(BuildJob(d / "f10m.elf", args.plugin, cfg, hog, depth, args.out / d.name,
                             args.tool_version))
    args.out.mkdir(parents=True, exist_ok=True)
    rows: list[str] = []
    unreachable = 0
    errors: list[str] = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        planned = list(pool.map(prepare, jobs))
        work = []
        for job, plans in planned:
            plans = plans[::max(1, -(-len(plans) // args.limit))] if args.limit else plans
            work += [(job, p, i) for i, p in enumerate(plans)]
        print(f"{len(work)} points in {len(jobs)} builds", file=sys.stderr, flush=True)
        for job, plans in planned:
            print(job.work.name, len(plans), dict(Counter(p.site.cls for p in plans)),
                  file=sys.stderr, flush=True)
        if args.plan_only:
            return
        # one line per finished point, flushed at once: a killed run keeps what it finished
        with (args.out / "points.partial.jsonl").open("w") as part:
            for status, text in pool.map(run_guarded, work):
                if status == "ok":
                    rows.append(text)
                    part.write(text + "\n")
                    part.flush()
                else:
                    unreachable += status != "error"
                    if status == "error":
                        errors.append(text)
                    print(status, text, file=sys.stderr, flush=True)
    (args.out / "points.jsonl").write_text("\n".join(rows) + "\n")
    (args.out / "points.partial.jsonl").unlink()
    (args.out / "meta.json").write_text(json.dumps({"planned": len(work),
                                                    "unreachable": unreachable,
                                                    "errors": errors}) + "\n")
    print(f"{len(rows)} points -> {args.out / 'points.jsonl'}")


def load(path: Path) -> list[PointResult]:
    return [PointResult.model_validate(json.loads(line)) for line in path.read_text().splitlines()
            if line.strip()]


if __name__ == "__main__":
    main()
