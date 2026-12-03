"""Gate V7 (proposal 3.3, 9): equivalence-class abstraction measurements on the f10m dry run.

V7 is a measurement gate: it checks that the pipeline is sound and complete and writes the
numbers to pilot/V7_abstraction.md. The compression and prediction figures are reported, never
asserted: the 80% / 20% reading of section 3.3 is a preregistered wording, not a threshold.
The dataset is pilot/V7_dryrun/points.jsonl, produced by
`python -m ppe.campaign.dryrun --tool-version <git describe> --out scratch/dryrun`.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from ppe.abstraction.partition import Partition, c0, refine
from ppe.abstraction.report import markdown, valid_points
from ppe.abstraction.static import static_report
from ppe.campaign.cleanup import cleanup_map
from ppe.campaign.dryrun import builds, cell_of, load
from ppe.campaign.e1 import PointResult, inventory_sites
from ppe.inject.qemu_replay import golden_run
from ppe.qemu.memtrace import EventKind

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "thumbv7em-none-eabihf"
DATA = ROOT / "pilot" / "V7_dryrun" / "points.jsonl"
REPORT = ROOT / "pilot" / "V7_abstraction.md"
PLUGIN = ROOT / "plugins" / "memtrace" / "memtrace.so"
SCRATCH = ROOT / "scratch" / "V7"


@pytest.fixture(scope="module")
def rows() -> list[PointResult]:
    assert DATA.is_file(), f"{DATA} missing: run the dry run (see the module docstring)"
    return load(DATA)


def test_dataset_covers_all_twelve_builds_with_current_provenance(rows: list[PointResult]) -> None:
    dirs = builds(BUILD)
    assert len(dirs) == 12
    want = {hashlib.sha256((d / "f10m.elf").read_bytes()).hexdigest(): cell_of(d) for d in dirs}
    assert {r.build_id for r in rows} == set(want), "stale or partial dataset"
    for r in rows:
        assert (r.config, r.hog, r.depth) == want[r.build_id]


def test_every_point_has_a_verdict_or_a_reason(rows: list[PointResult]) -> None:
    for r in rows:
        o = r.omega
        assert (o.validity == "valid") == (not o.invalid_reasons)
        assert r.signature.startswith("invalid:") == (o.validity != "valid")


def test_partition_is_sound_and_complete(rows: list[PointResult]) -> None:
    pts = valid_points(rows)
    assert pts, "no valid point in the dry run"
    part: Partition = refine(pts)
    members = sorted(m for c in part.classes for m in c.members)
    assert members == sorted(p.pid for p in pts), "a point is in no class or in two"
    assert part.classes == refine(pts).classes, "refinement is not deterministic"
    by = {p.pid: p for p in pts}
    for c in part.classes:
        assert all(c0(by[m]) == c.key for m in c.members)
        if c.homogeneous:
            assert len({by[m].sig for m in c.members}) == 1
    # a non-homogeneous class has members with identical sigma: nothing could separate them
    for c in part.irreducible:
        assert len({tuple(sorted(by[m].sigma.items(), key=lambda kv: kv[0])) for m in c.members}) == 1


def test_report_is_written(rows: list[PointResult]) -> None:
    sites: dict[str, tuple[int, int, int, float]] = {}
    for d in builds(BUILD):
        elf = d / "f10m.elf"
        all_sites = inventory_sites(elf)
        g = golden_run(elf, PLUGIN, sorted({s.dec for s in all_sites if s.dec}),
                       SCRATCH / d.name, 90.0, compact=True)
        reached = {r.pc for r in g if r.kind is EventKind.SITE}
        hit = [s for s in all_sites if s.dec in reached]
        rep = static_report(hit, cleanup_map(elf))
        sites[d.name] = (rep.sites, rep.classes, len(all_sites), rep.reduction)
    meta = json.loads((DATA.parent / "meta.json").read_text())
    text = markdown(rows, sites, unreachable=int(meta["unreachable"]))
    REPORT.write_text(text)
    assert "## Dynamic classes of points" in text and "Held-out prediction" in text
