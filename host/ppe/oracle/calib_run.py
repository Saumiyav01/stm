"""V3' orchestration: prepare one calib ELF, run the matrix and the golden loop in parallel."""
from __future__ import annotations

import hashlib
import os
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from ppe.oracle.calib import (
    GOLDEN,
    LOG_MARKERS,
    Cell,
    CellEnv,
    CellResult,
    GoldenRef,
    GoldenResult,
    calib_spec,
    golden_ref,
    matrix,
    measure_copyout_offset,
    measure_tick_per_stop,
    run_cell,
    run_golden_stopped,
)
from ppe.oracle.calib_params import patch_params
from ppe.oracle.replay import (
    Marker,
    MarkerPass,
    Pass2Observer,
    marker_hits,
    run_marker_pass,
    spec_markers,
    t3_marker,
)
from ppe.oracle.switch import (
    SwitchResult,
    amended_ranges,
    check_switch,
    exception_return_pcs,
    functions,
    literal_ranges,
)
from ppe.oracle.two_pass import shift_residuals
from ppe.qemu.memtrace import symbol_addrs


@dataclass(frozen=True)
class Prepared:
    env: CellEnv
    copyout_sp_off: int
    eps: int  # measured on the golden pair, applied to every cell
    golden_residuals: dict[str, list[int]]
    golden_hash: str  # Pass-2 trace hash of the reference stopped golden run


def _golden_pair(env: CellEnv, tag: str) -> tuple[MarkerPass, MarkerPass, list[Marker]]:
    syms = symbol_addrs(env.elf)
    elf = patch_params(env.elf, env.workdir / f"{tag}.elf", GOLDEN.params())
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


def prepare(elf: Path, so: Path, workdir: Path, horizon_s: float = 120.0) -> Prepared:
    """Measure the copy-out offset, then the golden references and the shift spread (epsilon)."""
    workdir.mkdir(parents=True, exist_ok=True)
    off = measure_copyout_offset(elf, so, workdir, horizon_s)
    zero = GoldenRef(0, 0)
    env = CellEnv(elf, so, workdir, calib_spec(elf, off, 0), zero, zero, horizon_s)
    p1, p2, markers = _golden_pair(env, "golden")
    ck = env.spec.checkpoint_markers[0]
    by = {m.name: m for m in markers}
    resid = shift_residuals(markers, p1.trace, p2.trace)
    eps = max((abs(x) for v in resid.values() for x in v), default=0)
    from ppe.oracle.calib import trace_hash
    full = replace(env, spec=calib_spec(elf, off, eps),
                   golden_unstopped=golden_ref(marker_hits(p1.trace, by[ck])),
                   golden_stopped=golden_ref(marker_hits(p2.trace, by[ck])))
    return Prepared(full, off, eps, resid, trace_hash(p2))


def _cell_worker(args: tuple[CellEnv, Cell, str]) -> CellResult:
    env, cell, tag = args
    return run_cell(env, cell, tag)


def default_workers() -> int:
    return max(1, (os.cpu_count() or 2) - 1)


def run_matrix(env: CellEnv, cells: Sequence[Cell], workers: int) -> list[CellResult]:
    jobs = [(env, c, f"cell{i:03d}") for i, c in enumerate(cells)]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_cell_worker, jobs))


# golden runs: Pass 1 of the golden firmware is computed once per worker process and ELF
_PAIRS: dict[Path, tuple[MarkerPass, list[Marker]]] = {}


def _golden_job(args: tuple[CellEnv, str]) -> GoldenResult:
    env, tag = args
    own = replace(env, workdir=env.workdir / f"w{os.getpid()}")
    if env.elf not in _PAIRS:
        p1, _, markers = _golden_pair(own, "ref")
        _PAIRS[env.elf] = (p1, markers)
    p1, markers = _PAIRS[env.elf]
    return run_golden_stopped(own, tag, p1, markers)


def _prepare_job(args: tuple[Path, Path, Path]) -> Prepared:
    return prepare(*args)


def _ticks_job(args: tuple[Path, Path, Path]) -> list[int]:
    return measure_tick_per_stop(*args)


def _switch_job(prep: Prepared) -> tuple[SwitchResult, SwitchResult, list[str]]:
    return cal_switch(prep)


# ---- whole-gate collection ---------------------------------------------------------------

@dataclass(frozen=True)
class V3pData:
    elf_sha256: dict[str, str]  # config -> sha256 of the calib ELF
    prepared: dict[str, Prepared]  # config -> offset / epsilon / golden reference
    cells: list[CellResult]  # matrix on `matrix_config`
    matrix_config: str
    golden: dict[str, list[GoldenResult]]
    tick_deltas: list[int]  # Hopter ticks between entry and return stop of one read
    switch_literal: SwitchResult
    switch_amended: SwitchResult
    switch_kernel_amended: list[str]


def cal_switch(prep: Prepared) -> tuple[SwitchResult, SwitchResult, list[str]]:
    """CAL-SWITCH on an unstopped golden run of one ELF, literal and amended kernel sets."""
    env = prep.env
    funcs = functions(env.elf)
    entry = next(f.lo for f in funcs if f.name == "PendSV")
    returns = exception_return_pcs(env.elf, funcs, "PendSV")
    if len(returns) != 1:
        raise ValueError(f"expected one exception return in PendSV, found {returns}")
    syms = symbol_addrs(env.elf)
    elf = patch_params(env.elf, env.workdir / "switch.elf", GOLDEN.params())
    ring = syms[env.spec.o1_symbol] + env.spec.ring_off
    mp = run_marker_pass(elf, env.so, [entry, *returns], Pass2Observer(env.spec, [], ring),
                         env.workdir / "switch", env.horizon_s)
    amended = amended_ranges(funcs, mp.trace, entry, returns)
    return (check_switch(mp.trace, funcs, literal_ranges(funcs), entry, returns),
            check_switch(mp.trace, funcs, amended, entry, returns),
            sorted(f.name for f in amended))


def collect_v3p(build: Path, so: Path, workdir: Path, golden_runs: int, workers: int,
                matrix_config: str = "B1r") -> V3pData:
    """Everything V3' needs, in one worker pool: the three `prepare` calls run in parallel, then
    the matrix, the golden runs, the tick measurement and CAL-SWITCH are all queued together."""
    cfgs = ("B0", "B1r", "B1c")
    elfs = {c: build / f"calib-{c}" / "calib.elf" for c in cfgs}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        prepared = dict(zip(cfgs, pool.map(
            _prepare_job, [(elfs[c], so, workdir / c) for c in cfgs]), strict=True))
        env = prepared[matrix_config].env
        cell_futs = [pool.submit(_cell_worker, (env, c, f"cell{i:03d}"))
                     for i, c in enumerate(matrix())]
        gold_futs = {c: [pool.submit(_golden_job, (prepared[c].env, f"g{i:04d}"))
                         for i in range(golden_runs)] for c in cfgs}
        tick_fut = pool.submit(_ticks_job, (elfs[matrix_config], so, workdir / "ticks"))
        switch_fut = pool.submit(_switch_job, prepared[matrix_config])
        cells = [f.result() for f in cell_futs]
        golden = {c: [f.result() for f in fs] for c, fs in gold_futs.items()}
        ticks, (lit, amd, names) = tick_fut.result(), switch_fut.result()
    return V3pData({c: hashlib.sha256(e.read_bytes()).hexdigest() for c, e in elfs.items()},
                   prepared, cells, matrix_config, golden, ticks, lit, amd, names)
