"""Gate V9 (Phase P7): the campaign orchestrator on a multi-config mini-campaign, end to end."""
from __future__ import annotations

import hashlib
import json
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from ppe.campaign.run import DATASET, MANIFEST, Summary, physical_cores, run_campaign
from ppe.campaign.shards import SCHEMA, Manifest, read_records, shard_path
from ppe.campaign.spec import CampaignSpec, load_spec, resolve_builds
from ppe.schemas.models import RunRecord

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "memtrace" / "memtrace.so"
CONFIGS = ("B0", "B1r", "B1c")
KS = (1, 3)
TOOL = "V9"
ENV = {"hog": False, "depth": "shallow"}  # the only environment the shipped ELFs realise


def elf_path(cfg: str) -> Path:
    return ROOT / "build" / "thumbv7em-none-eabihf" / cfg / "f10.elf"


def spec_json(configs: tuple[str, ...], name: str = "mini") -> str:
    return json.dumps({
        "name": name,
        # deliberately not in matrix order: the order must come from the matrix, not the file
        "builds": [{"config": c, "env": ENV, "elf": str(elf_path(c))} for c in reversed(configs)],
        "funcs": ["f10::body"], "classes": ["S2", "S1"], "ks": list(KS), "horizon_s": 30})


@dataclass(frozen=True)
class Campaign:
    root: Path
    spec: CampaignSpec
    sha: str
    first: Summary
    records: list[RunRecord]


def execute(spec: CampaignSpec, sha: str, root: Path, workers: int = 3) -> Summary:
    return run_campaign(spec, sha, root, PLUGIN, TOOL, workers)


@pytest.fixture(scope="session")
def campaign(tmp_path_factory: pytest.TempPathFactory) -> Campaign:
    for argv in (["make", "-C", str(ROOT), "elfs"], ["make", "-C", str(PLUGIN.parent)]):
        r = subprocess.run(argv, check=False, capture_output=True, text=True)
        assert r.returncode == 0, f"{argv} failed:\n{r.stdout}\n{r.stderr}"
    tmp = tmp_path_factory.mktemp("v7")
    spec_file = tmp / "spec.json"
    spec_file.write_text(spec_json(CONFIGS))
    spec, sha = load_spec(spec_file)
    root = tmp / "data"
    first = execute(spec, sha, root)
    return Campaign(root, spec, sha, first, read_records(root / DATASET))


def key_of(r: RunRecord) -> tuple[str, int, int]:
    """(build_id, site_pc, hit_k): the site address is embedded in site_id."""
    return (r.build_id, int(r.point.site_id.split(":")[1], 16), r.point.k)


def test_matrix_is_deterministic_and_validated(tmp_path: Path) -> None:
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(spec_json(CONFIGS))
    b.write_text(spec_json(tuple(reversed(CONFIGS))))
    builds = [resolve_builds(load_spec(p)[0]) for p in (a, b)]
    assert builds[0] == builds[1]
    assert [x.config for x in builds[0]] == list(CONFIGS)  # B0, B1r, B1c: matrix order
    assert [x.build_id for x in builds[0]] == [
        hashlib.sha256(elf_path(c).read_bytes()).hexdigest() for c in CONFIGS]
    twice = json.loads(spec_json(("B0",)))
    twice["builds"] *= 2
    with pytest.raises(ValueError, match="appears twice"):
        resolve_builds(CampaignSpec.model_validate(twice))
    same_elf = json.loads(spec_json(("B0", "B1r")))
    same_elf["builds"][0]["elf"] = same_elf["builds"][1]["elf"]
    with pytest.raises(ValueError, match="byte-identical"):
        resolve_builds(CampaignSpec.model_validate(same_elf))
    extra = json.loads(spec_json(("B0",)))
    extra["surprise"] = 1
    with pytest.raises(ValueError):
        CampaignSpec.model_validate(extra)


def test_dataset_schema_keys_and_rows(campaign: Campaign) -> None:
    table = pq.read_table(campaign.root / DATASET)
    assert table.schema.equals(SCHEMA)
    records = campaign.records
    keys = [key_of(r) for r in records]
    assert len(keys) == len(set(keys)) == 6
    assert Counter(r.point.config for r in records) == {c: 2 for c in CONFIGS}
    assert {r.point.k for r in records} == {1, 3}
    for r in records:
        assert r.build_id == hashlib.sha256(elf_path(r.point.config).read_bytes()).hexdigest()
        assert r.tool_version == TOOL
        assert "-icount shift=0,align=off,sleep=off" in r.qemu_cmdline  # ADR-003
    # deterministic order: matrix order, then site, then k
    order = [(CONFIGS.index(r.point.config), r.point.site_id, r.point.k) for r in records]
    assert order == sorted(order)


def test_derivable_oracle_fields_are_never_none(campaign: Campaign) -> None:
    for r in campaign.records:
        o = r.outcome
        assert None not in (o.s_state, o.l_others, o.max_blocked_icount, o.t["t0"]), r.run_id
        if r.point.config == "B0":
            assert (o.l_replacement, o.recovered) == (None, None)  # n/a for B0 (pilot/P05)
        else:
            assert None not in (o.l_replacement, o.recovered), r.run_id
        # not derivable from the evidence: stay None rather than guessed (pilot/P05)
        assert (o.s_read, o.s_isolation, o.d_out, o.missed_deadlines, o.detected,
                o.t["t4"]) == (None,) * 6


def test_outcomes_match_the_single_run_oracle_results(campaign: Campaign) -> None:
    """Same grounding as V5: B0 hangs and is safe but stuck; B1r/B1c recover."""
    by_cfg: dict[str, list[RunRecord]] = {c: [] for c in CONFIGS}
    for r in campaign.records:
        by_cfg[r.point.config].append(r)
    for r in by_cfg["B0"]:
        assert (r.outcome.terminal, r.outcome.l_others, r.outcome.label) == (
            "hang", False, "safe but stuck")
    for cfg in ("B1r", "B1c"):
        for r in by_cfg[cfg]:
            assert (r.outcome.terminal, r.outcome.recovered) == ("none", True), r.run_id


def test_manifest_describes_the_dataset(campaign: Campaign) -> None:
    raw = (campaign.root / MANIFEST).read_text()
    manifest = Manifest.model_validate_json(raw)
    assert manifest == campaign.first.manifest
    assert manifest.dataset_sha256 == hashlib.sha256(
        (campaign.root / DATASET).read_bytes()).hexdigest()
    assert manifest.spec_sha256 == campaign.sha
    assert manifest.plugin_sha256 == hashlib.sha256(PLUGIN.read_bytes()).hexdigest()
    assert manifest.runs == len(campaign.records) == sum(b.runs for b in manifest.builds)
    assert [b.config for b in manifest.builds] == list(CONFIGS)
    assert all(b.build_id == hashlib.sha256(Path(b.elf).read_bytes()).hexdigest()
               for b in manifest.builds)
    # every (site, k) is either a run or declared unreachable: nothing silently dropped
    assert all(b.runs + b.unreachable == b.sites * len(KS) for b in manifest.builds)


def test_workers_were_pinned_to_distinct_physical_cores(campaign: Campaign) -> None:
    cores = set(physical_cores())
    used = campaign.first.cpus
    assert used and used <= cores
    assert len(used) <= 3  # at most one core per worker; a worker's affinity is one CPU


def test_shards_are_atomic_and_one_per_run(campaign: Campaign) -> None:
    on_disk = sorted((campaign.root / "shards").rglob("*"))
    assert all(p.suffix == ".parquet" for p in on_disk if p.is_file())  # no *.tmp left behind
    assert len([p for p in on_disk if p.is_file()]) == len(campaign.records)
    for r in campaign.records:
        shard = shard_path(campaign.root, r.build_id, r.point.site_id, r.point.k)
        assert read_records(shard) == [r]


def test_resume_is_idempotent(campaign: Campaign) -> None:
    shards = [p for p in (campaign.root / "shards").rglob("*.parquet")]
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in shards}
    dataset = (campaign.root / DATASET).read_bytes()
    again = execute(campaign.spec, campaign.sha, campaign.root)
    assert (again.executed, again.skipped) == (0, 6)
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in shards} == before
    assert (campaign.root / DATASET).read_bytes() == dataset
    assert again.manifest == campaign.first.manifest


def test_resume_runs_only_the_missing_run_after_a_crash(campaign: Campaign, tmp_path: Path) -> None:
    root = tmp_path / "copy"
    subprocess.run(["cp", "-a", str(campaign.root), str(root)], check=True)
    victim = next(r for r in campaign.records if r.point.config == "B1r")
    shard = shard_path(root, victim.build_id, victim.point.site_id, victim.point.k)
    shard.unlink()
    (shard.parent / "stray-k9.parquet.tmp").write_bytes(b"half a write")  # crash mid-write
    (root / "work").mkdir(exist_ok=True)
    (root / "work" / "leftover").write_text("partial run")
    resumed = execute(campaign.spec, campaign.sha, root)
    assert (resumed.executed, resumed.skipped) == (1, 5)
    assert not list(root.rglob("*.tmp")) and not (root / "work" / "leftover").exists()
    new = {key_of(r): r for r in read_records(root / DATASET)}
    old = {key_of(r): r for r in campaign.records}
    assert new.keys() == old.keys() and len(new) == 6
    redone = new[key_of(victim)]
    # the rerun is a fresh QEMU: same deterministic result, only wall time and socket paths differ
    assert (redone.point, redone.outcome, redone.signature) == (
        victim.point, victim.outcome, victim.signature)
    assert all(new[k] == old[k] for k in old if k != key_of(victim))


def test_corrupt_or_foreign_shards_fail_loudly(campaign: Campaign, tmp_path: Path) -> None:
    root = tmp_path / "bad"
    subprocess.run(["cp", "-a", str(campaign.root), str(root)], check=True)
    victim = campaign.records[0]
    shard = shard_path(root, victim.build_id, victim.point.site_id, victim.point.k)
    # 1. wrong schema: a column dropped
    table = pq.read_table(shard).drop_columns(["wall_s"])
    pq.write_table(table, shard)
    with pytest.raises(ValueError, match="schema differs"):
        execute(campaign.spec, campaign.sha, root)
    # 2. truncated file
    shard.write_bytes(shard.read_bytes()[:50])
    with pytest.raises(pa.ArrowInvalid):
        execute(campaign.spec, campaign.sha, root)
    # 3. a shard from another tool version is not silently reused
    other = tmp_path / "other"
    subprocess.run(["cp", "-a", str(campaign.root), str(other)], check=True)
    with pytest.raises(ValueError, match="use a fresh --root"):
        run_campaign(campaign.spec, campaign.sha, other, PLUGIN, "another-version", 3)
    # 4. a shard that does not belong to the work list
    stray = tmp_path / "stray"
    subprocess.run(["cp", "-a", str(campaign.root), str(stray)], check=True)
    foreign = shard_path(stray, "0" * 64, "S2:0x08000000", 1)
    foreign.parent.mkdir(parents=True)
    foreign.write_bytes(shard.read_bytes())
    with pytest.raises(ValueError, match="outside this campaign"):
        execute(campaign.spec, campaign.sha, stray)


def test_worker_count_is_bounded_by_physical_cores(campaign: Campaign, tmp_path: Path) -> None:
    for workers in (0, len(physical_cores()) + 1):
        with pytest.raises(ValueError, match="physical cores"):
            execute(campaign.spec, campaign.sha, tmp_path / "w", workers)
