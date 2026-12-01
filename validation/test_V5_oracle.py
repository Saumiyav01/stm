"""Gate V5 (Phase P5): the derivable oracle predicates on real B0/B1r runs and on corrupted traces."""
from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from ppe.inject.campaign import run_campaign, run_dir
from ppe.inject.layout import MUTEX_OWNER_PTR, MUTEX_SYMBOL, FinalState, read_final
from ppe.oracle.classify import BLOCKED_FACTOR, classify
from ppe.oracle.score import main as score_main
from ppe.qemu.memtrace import CCMRAM, EventKind, TraceRecord, read_trace, symbol_addrs
from ppe.scanner.scan import scan_elf
from ppe.schemas.models import Config, Env, Outcome, RunRecord

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "memtrace" / "memtrace.so"


def elf_path(cfg: str) -> Path:
    return ROOT / "build" / "thumbv7em-none-eabihf" / cfg / "f10.elf"


@dataclass(frozen=True)
class Scored:
    work: Path
    record: RunRecord
    scored: RunRecord
    trace: list[TraceRecord]
    golden: list[TraceRecord]
    final: FinalState
    owner: int


@pytest.fixture(scope="session")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[Config, Scored]:
    for argv in (["make", "-C", str(ROOT), "elfs"], ["make", "-C", str(PLUGIN.parent)]):
        r = subprocess.run(argv, check=False, capture_output=True, text=True)
        assert r.returncode == 0, f"{argv} failed:\n{r.stdout}\n{r.stderr}"
    out: dict[Config, Scored] = {}
    for cfg in ("B0", "B1r"):
        elf = elf_path(cfg)
        sites = [s for s in scan_elf(elf, "V5") if s.func == "f10::body" and s.cls == "S2"]
        work = tmp_path_factory.mktemp(cfg)
        (record, _), = run_campaign(elf, PLUGIN, cfg, Env(hog=False, depth="shallow"), "V5",
                                    sites, [1], work, work / "runs.parquet", horizon_s=30.0)
        score_main(["--runs", str(work / "runs.parquet"), "--traces", str(work),
                    "--elf", str(elf), "--out", str(work / "scored.parquet")])
        (scored,) = [RunRecord.model_validate(r)
                     for r in pq.read_table(work / "scored.parquet").to_pylist()]
        where = run_dir(work, record.point.site_id, record.point.k)
        out[cfg] = Scored(
            work, record, scored, read_trace(where / "inject.trace"),
            read_trace(work / "golden" / "golden.trace"), read_final(where / "final.json"),
            symbol_addrs(elf)[MUTEX_SYMBOL] + MUTEX_OWNER_PTR)
    return out


def rescore(s: Scored, trace: list[TraceRecord] | None = None,
            final: FinalState | None = None) -> Outcome:
    return classify(s.record, s.trace if trace is None else trace, s.golden,
                    s.final if final is None else final, s.owner)


def test_scored_parquet_is_valid_and_grounded(runs: dict[Config, Scored]) -> None:
    for cfg, s in runs.items():
        o = s.scored.outcome
        assert s.scored.build_id == hashlib.sha256(elf_path(cfg).read_bytes()).hexdigest()
        assert o == rescore(s)
        # not derivable from the evidence: stay None (pilot/P05)
        assert (o.s_read, o.s_isolation, o.d_out, o.missed_deadlines, o.detected) == (None,) * 5
        assert o.t["t4"] is None
        assert o.s_state is not None and o.l_others is not None and o.max_blocked_icount is not None
        t = [x for x in (o.t[f"t{i}"] for i in range(4)) if x is not None]
        assert len(t) == 4 and t == sorted(t)


def test_real_b0_hangs_and_fails_liveness(runs: dict[Config, Scored]) -> None:
    s = runs["B0"]
    o = s.scored.outcome
    assert o.terminal == "hang" and not s.final.at_exit
    assert o.s_state is True  # the killed task held no lock
    assert o.l_others is False and o.label == "safe but stuck"
    assert (o.l_replacement, o.recovered) == (None, None)  # n/a for B0


def test_real_b1r_recovers(runs: dict[Config, Scored]) -> None:
    s = runs["B1r"]
    o = s.scored.outcome
    assert o.terminal == "none" and s.final.at_exit and s.final.shared_owner == 0
    assert (o.s_state, o.l_others, o.l_replacement, o.recovered) == (True, True, True, True)
    assert o.label == "recovered, exposure unknown"


def test_out_of_bounds_write_breaks_s_state(runs: dict[Config, Scored]) -> None:
    s = runs["B1r"]
    end = s.trace[-1].insn

    def with_store(addr: int) -> Outcome:
        return rescore(s, s.trace + [TraceRecord(end, 0x08000000, addr, EventKind.STORE, 4)])

    assert with_store(CCMRAM.stop - 4).s_state is True  # last word of CCMRAM is legal
    for addr in (CCMRAM.stop, 0x40000000, 0x20020000):  # FACT-MEM: just past each range, MMIO
        bad = with_store(addr)
        assert bad.s_state is False and bad.recovered is False and bad.label == "unsafe but running"


def test_leaked_mutex_breaks_s_state(runs: dict[Config, Scored]) -> None:
    s = runs["B1r"]
    o = rescore(s, final=replace(s.final, shared_owner=0x20001234))
    assert o.s_state is False and o.recovered is False and o.label == "unsafe but running"


def test_stuck_lock_activity_breaks_l_others(runs: dict[Config, Scored]) -> None:
    s = runs["B1r"]
    t3 = s.scored.outcome.t["t3"]
    assert t3 is not None
    stuck = [r for r in s.trace if not (r.kind is EventKind.STORE and r.addr == s.owner
                                        and r.insn > t3)]
    o = rescore(s, stuck)
    golden_locks = [r.insn for r in s.golden if r.kind is EventKind.STORE and r.addr == s.owner]
    golden_gap = max(b - a for a, b in pairwise(golden_locks))
    assert o.l_others is False and o.recovered is False
    assert o.max_blocked_icount is not None and o.max_blocked_icount > BLOCKED_FACTOR * golden_gap


def test_missing_replacement_breaks_l_replacement(runs: dict[Config, Scored]) -> None:
    s = runs["B1r"]
    sites = [r for r in s.trace if r.kind is EventKind.SITE]
    no_restart = [r for r in s.trace if r is not sites[-1]]  # the restarted body's entry
    o = rescore(s, no_restart)
    assert o.l_replacement is False and o.recovered is False
    no_landing = [r for r in s.trace if not (r.kind is EventKind.SVC and r.addr == 253)]
    o = rescore(s, no_landing)
    assert o.l_replacement is False and o.t["t3"] is None and o.recovered is False
