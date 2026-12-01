from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from ppe.schemas import Env, Outcome, Point, RunRecord, Site, StateClass, VVector
from ppe.schemas.export import MODELS, export_schemas

BID = "ab" * 32
PROV: dict[str, Any] = {"build_id": BID, "tool_version": "v0.1-3-gdeadbee"}


def site(**kw: Any) -> Site:
    d: dict[str, Any] = dict(
        PROV, site_id="S3:0x0800_1a3c", cls="S3", addr=0x08001A3C,
        panic_target="core::panicking::panic_bounds_check", func="f::g",
        src=None, in_drop=False, region="R",
    )
    return Site(**{**d, **kw})


def sigma(**kw: Any) -> StateClass:
    d: dict[str, Any] = dict(PROV, held_locks=["O1"], guard_depth=1, unwind_depth=0,
                             in_drop=False, runnable_prios=[3, 5])
    return StateClass(**{**d, **kw})


def point(**kw: Any) -> Point:
    d: dict[str, Any] = dict(PROV, site_id="S3:0x0800_1a3c", k=1, n=1234, config="B1c",
                             env=Env(hog=True, depth="deep"), sigma=sigma())
    return Point(**{**d, **kw})


def vvector(**kw: Any) -> VVector:
    d: dict[str, Any] = dict(
        PROV, regs={"r4": 1, "sp": 2}, frames=[("f", 0x2000_0000)], landing_pads=[0x100],
        live_drops=[], locks=[], task_flags={"IN_DROP": 0}, task={"prio": 3},
        sched_effects={},
    )
    return VVector(**{**d, **kw})


def outcome(**kw: Any) -> Outcome:
    d: dict[str, Any] = dict(
        PROV, s_state=True, s_read=True, s_isolation=True, l_others=True,
        l_replacement=True, max_blocked_icount=0, d_out=10, missed_deadlines=0,
        recovered=True, terminal="none", detected=False, t={"t0": 1, "t4": None},
        label="recovered clean",
    )
    return Outcome(**{**d, **kw})


def run(**kw: Any) -> RunRecord:
    d: dict[str, Any] = dict(PROV, run_id="r1", point=point(), outcome=outcome(),
                             signature="sig", seed=None, wall_s=1.5, qemu_cmdline="qemu ...")
    return RunRecord(**{**d, **kw})


ALL = [site, sigma, point, vvector, outcome, run]


@pytest.mark.parametrize("factory", ALL)
def test_roundtrip_json(factory: Any) -> None:
    obj = factory()
    assert type(obj).model_validate_json(obj.model_dump_json()) == obj


@pytest.mark.parametrize("factory", ALL)
def test_provenance_required(factory: Any) -> None:
    data = factory().model_dump()
    for field in ("build_id", "tool_version"):
        bad = {k: v for k, v in data.items() if k != field}
        with pytest.raises(ValidationError):
            type(factory()).model_validate(bad)


@pytest.mark.parametrize("factory", ALL)
def test_extra_fields_and_frozen(factory: Any) -> None:
    obj = factory()
    with pytest.raises(ValidationError):
        type(obj).model_validate({**obj.model_dump(), "bogus": 1})
    with pytest.raises(ValidationError):
        obj.build_id = "0" * 64


@pytest.mark.parametrize("bid", ["", "AB" * 32, "ab" * 31, "zz" * 32])
def test_bad_build_id(bid: str) -> None:
    with pytest.raises(ValidationError):
        site(build_id=bid)


def test_empty_tool_version() -> None:
    with pytest.raises(ValidationError):
        site(tool_version="  ")


def test_strict_no_coercion() -> None:
    with pytest.raises(ValidationError):
        site(addr="123")
    with pytest.raises(ValidationError):
        site(in_drop=1)
    with pytest.raises(ValidationError):
        point(k=1.0)


def test_site_validation() -> None:
    with pytest.raises(ValidationError):
        site(cls="Z")
    with pytest.raises(ValidationError):
        site(cls="S1")  # site_id prefix says S3
    with pytest.raises(ValidationError):
        site(site_id="S3:1a3c")
    with pytest.raises(ValidationError):
        site(addr=-1)


def test_point_validation() -> None:
    with pytest.raises(ValidationError):
        point(config="B3")
    with pytest.raises(ValidationError):
        point(k=0)
    with pytest.raises(ValidationError):
        point(sigma=sigma(build_id="cd" * 32))
    with pytest.raises(ValidationError):
        sigma(guard_depth=-1)


def test_outcome_validation() -> None:
    with pytest.raises(ValidationError):
        outcome(terminal="crash")
    assert outcome(recovered=None, d_out=None).recovered is None
    with pytest.raises(ValidationError):
        outcome(t={"t0": "1"})


def test_run_provenance_consistency() -> None:
    with pytest.raises(ValidationError):
        run(point=point(build_id="cd" * 32, sigma=sigma(build_id="cd" * 32)))
    with pytest.raises(ValidationError):
        run(wall_s=-0.1)


def test_vvector_frames_tuple_json() -> None:
    v = vvector()
    assert v.frames == [("f", 0x2000_0000)]
    assert VVector.model_validate_json(v.model_dump_json()).frames == v.frames


def test_export_schemas(tmp_path: Path) -> None:
    paths = export_schemas(tmp_path)
    assert {p.name for p in paths} == {f"{m.__name__}.schema.json" for m in MODELS}
    assert len(paths) == 6
    for p in paths:
        schema = json.loads(p.read_text())
        assert schema["additionalProperties"] is False
        assert {"build_id", "tool_version"} <= set(schema["required"])
    assert export_schemas(tmp_path) == paths  # idempotent
