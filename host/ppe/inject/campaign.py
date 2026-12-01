"""Campaign runner: golden run, planned (site, k) points, injections, RunRecord Parquet rows."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ppe.inject.qemu_replay import (
    RawRun,
    Trigger,
    entry_offset,
    golden_run,
    hits,
    inject,
    replays_golden,
    trigger_for,
)
from ppe.qemu.memtrace import TraceRecord
from ppe.schemas.models import Config, Env, Outcome, Point, RunRecord, Site, StateClass, Terminal

# Blueprint 4a.5: the unwinder entry must be hit within a bound of the golden n. The bound covers
# the SysTick handler that runs on resume (188 instructions) and the shift of later stops.
ENTRY_BOUND = 5000
LOCK_NAME = "SHARED"  # firmware/src/main.rs: the only Mutex in F10


@dataclass(frozen=True)
class PlannedPoint:
    trigger: Trigger
    k: int
    n: int  # golden instruction count at the k-th execution of the trigger (t0)


def plan_points(golden: list[TraceRecord], sites: list[Site], ks: list[int]) -> list[PlannedPoint]:
    """Points whose trigger the golden run executes at least k times; the rest are unreachable."""
    points: list[PlannedPoint] = []
    for site in sites:
        trigger = trigger_for(site)
        counts = hits(golden, trigger.pc)
        points += [PlannedPoint(trigger, k, counts[k - 1]) for k in ks if k <= len(counts)]
    return points


def run_dir(workdir: Path, site_id: str, k: int) -> Path:
    return workdir / f"{site_id}-k{k}".replace(":", "_")


def signature(outcome: Outcome, point: Point) -> str:
    """hash(outcome tuple, site, sigma); the derived label is excluded (blueprint 5e)."""
    return hashlib.sha256(json.dumps(
        [outcome.model_dump(exclude={"label"}), point.site_id, point.sigma.model_dump()],
        sort_keys=True).encode()).hexdigest()


def _terminal(run: RawRun, golden: list[TraceRecord], n: int) -> Terminal:
    offset = entry_offset(run, n)
    if offset is None or abs(offset) > ENTRY_BOUND or not replays_golden(golden, run):
        return "T0a"
    return "hang" if run.timed_out else "none"


def to_record(run: RawRun, point: PlannedPoint, golden: list[TraceRecord], config: Config,
              env: Env, build_id: str, tool_version: str) -> RunRecord:
    prov = {"build_id": build_id, "tool_version": tool_version}
    site = point.trigger.site
    snap = run.snapshot
    sigma = StateClass(
        **prov,
        held_locks=[LOCK_NAME] if snap.mutex_owner_addr == snap.task_addr else [],
        guard_depth=None, unwind_depth=None, in_drop=site.in_drop, runnable_prios=None,
    )
    pt = Point(**prov, site_id=site.site_id, k=point.k, n=point.n, config=config, env=env,
               sigma=sigma)
    outcome = Outcome(
        **prov, s_state=None, s_read=None, s_isolation=None, l_others=None, l_replacement=None,
        max_blocked_icount=None, d_out=None, missed_deadlines=None, recovered=None,
        terminal=_terminal(run, golden, point.n), detected=None,
        t={"t0": point.n, "t1": None, "t2": None, "t3": None, "t4": None},
        label="unclassified",
    )
    return RunRecord(**prov, run_id=f"{build_id[:12]}-{config}-{site.site_id}-k{point.k}", point=pt,
                     outcome=outcome, signature=signature(outcome, pt), seed=None, wall_s=run.wall_s,
                     qemu_cmdline=" ".join(run.cmdline))


def write_parquet(records: list[RunRecord], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [r.model_dump() for r in records]
    pq.write_table(pa.Table.from_pylist(rows), path, compression="none")


def run_campaign(elf: Path, so: Path, config: Config, env: Env, tool_version: str,
                 sites: list[Site], ks: list[int], workdir: Path, out: Path,
                 horizon_s: float) -> list[tuple[RunRecord, RawRun]]:
    build_id = hashlib.sha256(elf.read_bytes()).hexdigest()
    pcs = sorted({trigger_for(s).pc for s in sites})
    golden = golden_run(elf, so, pcs, workdir / "golden", horizon_s)
    runs: list[tuple[RunRecord, RawRun]] = []
    for point in plan_points(golden, sites, ks):
        run = inject(elf, so, point.trigger, point.k,
                     run_dir(workdir, point.trigger.site.site_id, point.k), horizon_s)
        runs.append((to_record(run, point, golden, config, env, build_id, tool_version), run))
    write_parquet([record for record, _ in runs], out)
    return runs
