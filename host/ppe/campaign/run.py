"""Campaign orchestrator (blueprint 6b): resumable, deterministic, one pinned QEMU per worker.

    python -m ppe.campaign --spec <spec.json> [--root data] [--workers N]

Work list = every (build, site, k) the golden run reaches, in matrix order. A finished run is a
shard under <root>/shards/; a rerun skips every shard that validates. Finished shards are merged
into <root>/campaign_runs.parquet and described by <root>/manifest.json.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import multiprocessing
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from multiprocessing.queues import Queue
from pathlib import Path
from types import FrameType

from ppe.campaign.shards import (
    TMP_SUFFIX,
    BuildSummary,
    Key,
    Manifest,
    key,
    read_records,
    shard_path,
    underived,
    write_records,
    write_text_atomic,
)
from ppe.campaign.spec import Build, CampaignSpec, load_spec, resolve_builds
from ppe.inject.campaign import PlannedPoint, plan_points, run_dir, to_record
from ppe.inject.layout import MUTEX_OWNER_PTR, MUTEX_SYMBOL
from ppe.inject.qemu_replay import golden_run, inject, trigger_for
from ppe.oracle.score import score_record
from ppe.qemu.memtrace import TraceRecord, read_trace, symbol_addrs
from ppe.scanner.scan import scan_elf
from ppe.schemas.models import RunRecord, Site

T0A_RERUNS = 2  # blueprint 6b: a T0a run is rerun at most twice, then kept and flagged by terminal
BUDGET_RUNS = 50  # blueprint 6b: print the extrapolated wall time once this many runs finished
DATASET = "campaign_runs.parquet"
MANIFEST = "manifest.json"


@dataclass(frozen=True)
class GoldenJob:
    build: Build
    pcs: list[int]
    work: Path  # <root>/work/<build_id[:12]>
    so: Path
    horizon_s: float


@dataclass(frozen=True)
class Job:
    build: Build
    site: Site
    k: int
    n: int  # golden icount at the k-th execution of the trigger
    golden: Path
    work: Path
    shard: Path
    so: Path
    horizon_s: float
    tool_version: str


@dataclass(frozen=True)
class Done:
    run_id: str
    cpus: tuple[int, ...]  # affinity of the worker that ran it


@dataclass(frozen=True)
class Summary:
    executed: int
    skipped: int
    cpus: frozenset[int]
    manifest: Manifest


def _parse_cpus(text: str) -> list[int]:
    cpus: list[int] = []
    for part in text.strip().split(","):
        lo, _, hi = part.partition("-")
        cpus += range(int(lo), int(hi or lo) + 1)
    return cpus


def physical_cores() -> list[int]:
    """One CPU id per physical core in this process's affinity (SMT siblings are left idle)."""
    cores: list[int] = []
    seen: set[int] = set()
    for cpu in sorted(os.sched_getaffinity(0)):
        if cpu in seen:
            continue
        siblings = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list")
        seen |= set(_parse_cpus(siblings.read_text()))
        cores.append(cpu)
    return cores


def _on_sigterm(signum: int, frame: FrameType | None) -> None:
    raise SystemExit(1)  # unwinds `inject`'s finally, which kills its QEMU


def _init_worker(cores: Queue[int]) -> None:
    signal.signal(signal.SIGTERM, _on_sigterm)
    os.sched_setaffinity(0, {cores.get(timeout=30)})  # QEMU children inherit the pin


@functools.lru_cache(maxsize=4)
def _load_golden(path: Path) -> list[TraceRecord]:
    return read_trace(path)


def golden_trace_path(work: Path) -> Path:
    return work / "golden" / "golden.trace"


def run_golden(job: GoldenJob) -> None:
    golden_run(job.build.elf, job.so, job.pcs, job.work / "golden", job.horizon_s)


def run_job(job: Job) -> Done:
    """Inject, score with the oracle, checkpoint the shard. Anything unexpected raises."""
    golden = _load_golden(job.golden)
    owner_addr = symbol_addrs(job.build.elf)[MUTEX_SYMBOL] + MUTEX_OWNER_PTR  # FACT-OFF
    point = PlannedPoint(trigger_for(job.site), job.k, job.n)
    where = run_dir(job.work, job.site.site_id, job.k)
    for _ in range(T0A_RERUNS + 1):
        if where.exists():
            shutil.rmtree(where)
        raw = inject(job.build.elf, job.so, point.trigger, job.k, where, job.horizon_s)
        record = to_record(raw, point, golden, job.build.config, job.build.env,
                           job.build.build_id, job.tool_version)
        if record.outcome.terminal != "T0a":
            break
    scored = score_record(record, raw.trace, golden, raw.final, owner_addr)
    if missing := underived(scored):
        raise ValueError(f"{scored.run_id}: derivable oracle fields missing: {missing}")
    write_records(job.shard, [scored])
    shutil.rmtree(where)
    return Done(scored.run_id, tuple(sorted(os.sched_getaffinity(0))))


def _done_shard(job: Job) -> bool:
    """True if the shard exists and is a valid, current record of exactly this job."""
    if not job.shard.exists():
        return False
    (record,) = read_records(job.shard)
    expected: Key = (job.build.build_id, job.site.site_id, job.k)
    if key(record) != expected or record.tool_version != job.tool_version:
        raise ValueError(f"{job.shard}: holds {key(record)} at {record.tool_version!r}, "
                         f"expected {expected} at {job.tool_version!r}; use a fresh --root")
    if missing := underived(record):
        raise ValueError(f"{job.shard}: derivable oracle fields missing: {missing}")
    return True


def _select_sites(build: Build, spec: CampaignSpec, tool_version: str) -> list[Site]:
    sites = sorted((s for s in scan_elf(build.elf, tool_version)
                    if s.func in spec.funcs and s.cls in spec.classes), key=lambda s: s.site_id)
    if not sites:
        raise ValueError(f"{build.elf}: no {spec.classes} site in {spec.funcs}")
    return sites


def _discard_partial(root: Path) -> None:
    """Blueprint 6b: partial runs are discarded (temp files, scratch directories)."""
    for tmp in root.rglob(f"*{TMP_SUFFIX}"):
        tmp.unlink()
    if (root / "work").exists():
        shutil.rmtree(root / "work")


def run_campaign(spec: CampaignSpec, spec_sha256: str, root: Path, so: Path, tool_version: str,
                 workers: int) -> Summary:
    builds = resolve_builds(spec)
    cores = physical_cores()
    if not 1 <= workers <= len(cores):
        raise ValueError(f"workers must be in 1..{len(cores)} (physical cores), got {workers}")
    root.mkdir(parents=True, exist_ok=True)
    _discard_partial(root)
    ks = sorted(set(spec.ks))
    sites = {b.build_id: _select_sites(b, spec, tool_version) for b in builds}
    work = {b.build_id: root / "work" / b.build_id[:12] for b in builds}

    ctx = multiprocessing.get_context("spawn")
    core_queue: Queue[int] = ctx.Queue()
    for cpu in cores[:workers]:
        core_queue.put(cpu)
    cpus: set[int] = set()
    executed = skipped = 0
    jobs: list[Job] = []
    counts: dict[str, tuple[int, int]] = {}  # build_id -> (runs, unreachable)
    with ctx.Pool(workers, _init_worker, (core_queue,)) as pool:
        pool.map(run_golden, [
            GoldenJob(b, sorted({trigger_for(s).pc for s in sites[b.build_id]}), work[b.build_id],
                      so, spec.horizon_s) for b in builds], chunksize=1)
        for b in builds:
            golden = golden_trace_path(work[b.build_id])
            planned = plan_points(read_trace(golden), sites[b.build_id], ks)
            counts[b.build_id] = (len(planned), len(sites[b.build_id]) * len(ks) - len(planned))
            jobs += [Job(b, p.trigger.site, p.k, p.n, golden, work[b.build_id],
                         shard_path(root, b.build_id, p.trigger.site.site_id, p.k), so,
                         spec.horizon_s, tool_version) for p in planned]
        pending = [j for j in jobs if not _done_shard(j)]
        skipped = len(jobs) - len(pending)
        start = time.monotonic()
        for done in pool.imap_unordered(run_job, pending, chunksize=1):
            executed += 1
            cpus.update(done.cpus)
            if executed == BUDGET_RUNS:
                per_run = (time.monotonic() - start) / executed
                print(f"budget: {executed} runs in {time.monotonic() - start:.0f}s; "
                      f"{len(pending) - executed} left, about "
                      f"{per_run * (len(pending) - executed) / workers / 3600:.2f} h on "
                      f"{workers} workers", flush=True)
    return Summary(executed, skipped, frozenset(cpus),
                   _merge(spec, spec_sha256, root, so, tool_version, builds, sites, counts, jobs))


def _merge(spec: CampaignSpec, spec_sha256: str, root: Path, so: Path, tool_version: str,
           builds: list[Build], sites: dict[str, list[Site]],
           counts: dict[str, tuple[int, int]], jobs: list[Job]) -> Manifest:
    on_disk = {p for p in (root / "shards").rglob("*.parquet")}
    if extra := on_disk - {j.shard for j in jobs}:
        raise ValueError(f"shards outside this campaign's work list: {sorted(extra)}")
    records: list[RunRecord] = []
    for job in jobs:  # matrix order
        (record,) = read_records(job.shard)
        records.append(record)
    if len({key(r) for r in records}) != len(records):
        raise ValueError("duplicate (build_id, site_id, k) in the campaign")
    dataset = root / DATASET
    write_records(dataset, records)
    manifest = Manifest(
        campaign=spec.name, tool_version=tool_version, spec_sha256=spec_sha256,
        plugin_sha256=hashlib.sha256(so.read_bytes()).hexdigest(),
        builds=[BuildSummary(config=b.config, env=b.env, elf=str(b.elf), build_id=b.build_id,
                             sites=len(sites[b.build_id]), runs=counts[b.build_id][0],
                             unreachable=counts[b.build_id][1]) for b in builds],
        runs=len(records), dataset=DATASET,
        dataset_sha256=hashlib.sha256(dataset.read_bytes()).hexdigest())
    write_text_atomic(root / MANIFEST, manifest.model_dump_json(indent=2) + "\n")
    return manifest


def _git_describe() -> str:
    return subprocess.run(["git", "describe", "--tags", "--always", "--dirty"], check=True,
                          capture_output=True, text=True).stdout.strip()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--root", type=Path, default=Path("data"))
    ap.add_argument("--plugin", type=Path, default=Path("plugins/memtrace/memtrace.so"))
    ap.add_argument("--workers", type=int, default=max(1, len(physical_cores()) - 1))
    ap.add_argument("--tool-version", default=None, help="default: git describe --dirty")
    args = ap.parse_args(argv)
    spec, sha = load_spec(args.spec)
    summary = run_campaign(spec, sha, args.root, args.plugin,
                           args.tool_version or _git_describe(), args.workers)
    print(f"{summary.manifest.runs} runs ({summary.executed} executed, {summary.skipped} resumed) "
          f"-> {args.root / DATASET}", file=sys.stdout)


if __name__ == "__main__":
    main()
