"""Gate V4 (Phase P4 subset): real panic injections on B0 and B1r through GDB-RSP + QMP."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from ppe.inject.campaign import run_campaign
from ppe.inject.layout import MUTEX_OWNER_PTR, MUTEX_SYMBOL, STATE_RUNNING
from ppe.inject.qemu_replay import RawRun
from ppe.qemu.memtrace import EventKind, read_trace, symbol_addrs
from ppe.scanner.scan import scan_elf
from ppe.schemas.models import Config, Env, RunRecord

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "memtrace" / "memtrace.so"
KS = [1, 3]
# The F10 body entry is hit once per task: HIGH, MED, LOW (priorities 4, 6, 8; firmware/src/main.rs).
PRIORITY_AT_HIT = {1: 4, 3: 8}
PERIODS, TASKS = 20, 3  # firmware/src/main.rs
# B0 tasks are not restartable, so the killed task never reports done and main waits forever.
EXPECTED_TERMINAL = {"B0": "hang", "B1r": "none"}
Runs = list[tuple[RunRecord, RawRun]]


@pytest.fixture(scope="session", autouse=True)
def built() -> None:
    for argv in (["make", "-C", str(ROOT), "elfs"], ["make", "-C", str(PLUGIN.parent)]):
        r = subprocess.run(argv, check=False, capture_output=True, text=True)
        assert r.returncode == 0, f"{argv} failed:\n{r.stdout}\n{r.stderr}"


def elf_path(cfg: str) -> Path:
    return ROOT / "build" / "thumbv7em-none-eabihf" / cfg / "f10.elf"


@pytest.fixture(scope="session", params=["B0", "B1r"])
def campaign(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
             ) -> tuple[Config, Path, Runs]:
    cfg: Config = request.param
    elf = elf_path(cfg)
    sites = [s for s in scan_elf(elf, "V4") if s.func == "f10::body" and s.cls == "S2"]
    work = tmp_path_factory.mktemp(cfg)
    runs = run_campaign(elf, PLUGIN, cfg, Env(hog=False, depth="shallow"), "V4", sites, KS,
                        work, work / "runs.parquet", horizon_s=30.0)
    return cfg, work, runs


def test_unwinder_fires_in_memtrace(campaign: tuple[Config, Path, Runs]) -> None:
    _, _, runs = campaign
    assert len(runs) == len(KS)
    for _, raw in runs:
        events = [(r.kind, r.addr) for r in raw.trace
                  if r.kind is EventKind.UNWIND_ENTRY or (r.kind is EventKind.SVC and r.addr != 255)]
        assert events == [(EventKind.UNWIND_ENTRY, 0), (EventKind.SVC, 252),
                          (EventKind.SVC, 253)], events


def test_parquet_rows_are_valid_run_records(campaign: tuple[Config, Path, Runs]) -> None:
    cfg, work, runs = campaign
    rows = pq.read_table(work / "runs.parquet").to_pylist()
    back = [RunRecord.model_validate(row) for row in rows]
    assert back == [record for record, _ in runs]
    build_id = hashlib.sha256(elf_path(cfg).read_bytes()).hexdigest()
    assert len({r.run_id for r in back}) == len(KS)
    for r in back:
        assert r.build_id == build_id and r.point.config == cfg
        assert r.outcome.terminal == EXPECTED_TERMINAL[cfg], r.outcome.terminal
        assert r.outcome.t["t0"] == r.point.n


def test_snapshot_matches_task_layout(campaign: tuple[Config, Path, Runs]) -> None:
    _, _, runs = campaign
    for record, raw in runs:
        task = raw.snapshot.task
        assert task.intrinsic_priority == PRIORITY_AT_HIT[record.point.k]
        assert task.inherited_priority is None and task.state == STATE_RUNNING
        assert not (task.is_unwinding or task.has_restarted or task.concurrent_restartable)
        assert 0x20000000 <= raw.snapshot.task_addr < 0x20020000
        assert raw.snapshot.mutex_owner_addr is None  # SHARED is free at a task's entry


def test_mutex_owner_offset_is_written_by_lock(campaign: tuple[Config, Path, Runs]) -> None:
    """Stores to SHARED+4 (FACT-OFF owner pointer): 2 per critical section, plus 1 unexplained."""
    cfg, work, _ = campaign
    owner = symbol_addrs(elf_path(cfg))[MUTEX_SYMBOL] + MUTEX_OWNER_PTR
    golden = read_trace(work / "golden" / "golden.trace")
    stores = sum(1 for r in golden if r.kind is EventKind.STORE and r.addr == owner)
    sections = PERIODS * TASKS + 1
    assert stores == 2 * sections + 1, stores
