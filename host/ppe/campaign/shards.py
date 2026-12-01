"""Parquet shards and the unified dataset: one explicit Arrow schema, atomic fsync'd writes.

A shard holds exactly one RunRecord and is the checkpoint of one finished run. A file either
exists complete or does not exist: it is written under `.tmp`, fsync'd and renamed.
"""
from __future__ import annotations

import os
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict

from ppe.schemas.models import Env, RunRecord

TMP_SUFFIX = ".tmp"


def _f(name: str, typ: pa.DataType, nullable: bool = False) -> pa.Field[pa.DataType]:
    return pa.field(name, typ, nullable=nullable)


_PROV = [_f("build_id", pa.string()), _f("tool_version", pa.string())]
_SIGMA = pa.struct([
    *_PROV, _f("held_locks", pa.list_(pa.string())), _f("guard_depth", pa.int64(), True),
    _f("unwind_depth", pa.int64(), True), _f("in_drop", pa.bool_()),
    _f("runnable_prios", pa.list_(pa.int64()), True)])
_POINT = pa.struct([
    *_PROV, _f("site_id", pa.string()), _f("k", pa.int64()), _f("n", pa.int64()),
    _f("config", pa.string()),
    _f("env", pa.struct([_f("hog", pa.bool_()), _f("depth", pa.string())])),
    _f("sigma", _SIGMA)])
_T = pa.struct([_f(f"t{i}", pa.int64(), True) for i in range(5)])
_OUTCOME = pa.struct([
    *_PROV, _f("s_state", pa.bool_(), True), _f("s_read", pa.bool_(), True),
    _f("s_isolation", pa.bool_(), True), _f("l_others", pa.bool_(), True),
    _f("l_replacement", pa.bool_(), True), _f("max_blocked_icount", pa.int64(), True),
    _f("d_out", pa.int64(), True), _f("missed_deadlines", pa.int64(), True),
    _f("recovered", pa.bool_(), True), _f("terminal", pa.string()),
    _f("detected", pa.bool_(), True), _f("t", _T), _f("label", pa.string())])
SCHEMA = pa.schema([
    *_PROV, _f("run_id", pa.string()), _f("point", _POINT), _f("outcome", _OUTCOME),
    _f("signature", pa.string()), _f("seed", pa.int64(), True), _f("wall_s", pa.float64()),
    _f("qemu_cmdline", pa.string())])

Key = tuple[str, str, int]  # (build_id, site_id, k); site_id embeds the site address


def key(record: RunRecord) -> Key:
    return (record.build_id, record.point.site_id, record.point.k)


def shard_path(root: Path, build_id: str, site_id: str, k: int) -> Path:
    return root / "shards" / build_id / f"{site_id}-k{k}.parquet".replace(":", "_")


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read_records(path: Path) -> list[RunRecord]:
    """Records of a shard or of the dataset; raises unless the file has exactly SCHEMA."""
    table = pq.read_table(path)
    if not table.schema.equals(SCHEMA):
        raise ValueError(f"{path}: schema differs from the campaign schema:\n{table.schema}")
    return [RunRecord.model_validate(row) for row in table.to_pylist()]


def write_records(path: Path, records: list[RunRecord]) -> None:
    """Atomically write `records`, then read the file back and require it to be identical."""
    table = pa.Table.from_pylist([r.model_dump() for r in records], schema=SCHEMA)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + TMP_SUFFIX)
    with tmp.open("wb") as f:
        pq.write_table(table, f, compression="none")
        f.flush()
        os.fsync(f.fileno())
    if read_records(tmp) != records:
        raise ValueError(f"{path}: records changed in the Parquet round trip")
    os.replace(tmp, path)
    _fsync_dir(path.parent)


def underived(record: RunRecord) -> list[str]:
    """Oracle fields that pilot/P05 says are derivable but are None (B0: l_replacement and
    recovered are n/a and must be None)."""
    o = record.outcome
    derivable = {"s_state": o.s_state, "l_others": o.l_others,
                 "max_blocked_icount": o.max_blocked_icount, "t0": o.t["t0"]}
    if record.point.config != "B0":
        derivable |= {"l_replacement": o.l_replacement, "recovered": o.recovered}
    missing = [name for name, value in derivable.items() if value is None]
    if record.point.config == "B0":
        missing += [f"{name} (must be None for B0)" for name, value in
                    (("l_replacement", o.l_replacement), ("recovered", o.recovered))
                    if value is not None]
    return missing


class BuildSummary(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    config: str
    env: Env
    elf: str
    build_id: str
    sites: int
    runs: int
    unreachable: int  # (site, k) pairs the golden run never reaches k times


class Manifest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    campaign: str
    tool_version: str
    spec_sha256: str
    plugin_sha256: str
    builds: list[BuildSummary]
    runs: int
    dataset: str
    dataset_sha256: str


def write_text_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + TMP_SUFFIX)
    with tmp.open("w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _fsync_dir(path.parent)
