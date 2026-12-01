"""Batch scorer: RunRecord Parquet + trace directory -> RunRecord Parquet with oracle Outcomes.

    python -m ppe.oracle.score --runs runs.parquet --traces <campaign workdir> --elf f10.elf \\
        --out scored.parquet
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import pyarrow.parquet as pq

from ppe.inject.campaign import run_dir, signature, write_parquet
from ppe.inject.layout import MUTEX_OWNER_PTR, MUTEX_SYMBOL, FinalState, read_final
from ppe.oracle.classify import classify
from ppe.qemu.memtrace import TraceRecord, read_trace, symbol_addrs
from ppe.schemas.models import RunRecord


def score_record(record: RunRecord, trace: list[TraceRecord], golden: list[TraceRecord],
                 final: FinalState, owner_addr: int) -> RunRecord:
    """The record with its oracle Outcome and the signature recomputed from it."""
    outcome = classify(record, trace, golden, final, owner_addr)
    return RunRecord(
        build_id=record.build_id, tool_version=record.tool_version, run_id=record.run_id,
        point=record.point, outcome=outcome, signature=signature(outcome, record.point),
        seed=record.seed, wall_s=record.wall_s, qemu_cmdline=record.qemu_cmdline)


def score_file(runs: Path, traces: Path, elf: Path, out: Path) -> list[RunRecord]:
    build_id = hashlib.sha256(elf.read_bytes()).hexdigest()
    owner_addr = symbol_addrs(elf)[MUTEX_SYMBOL] + MUTEX_OWNER_PTR  # FACT-OFF
    golden = read_trace(traces / "golden" / "golden.trace")
    scored: list[RunRecord] = []
    for row in pq.read_table(runs).to_pylist():
        record = RunRecord.model_validate(row)
        if record.build_id != build_id:
            raise ValueError(f"{record.run_id}: recorded for another build than {elf}")
        where = run_dir(traces, record.point.site_id, record.point.k)
        scored.append(score_record(record, read_trace(where / "inject.trace"), golden,
                                   read_final(where / "final.json"), owner_addr))
    write_parquet(scored, out)
    return scored


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", type=Path, required=True)
    ap.add_argument("--traces", type=Path, required=True)
    ap.add_argument("--elf", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    for r in score_file(args.runs, args.traces, args.elf, args.out):
        o = r.outcome
        print(f"{r.run_id}: terminal={o.terminal} s_state={o.s_state} l_others={o.l_others} "
              f"l_replacement={o.l_replacement} recovered={o.recovered} label={o.label!r}")


if __name__ == "__main__":
    main()
