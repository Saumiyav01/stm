"""Unit tests of the state-class abstraction (proposal 3.3) on synthetic points."""
from __future__ import annotations

from ppe.abstraction.partition import (
    Pt,
    c0,
    held_out_prediction,
    interesting,
    predict,
    refine,
    wilson,
)


def pt(pid: int, sig: str, count: int = 4, owner: str = "victim", **extra: int | str | None) -> Pt:
    sigma: dict[str, int | str | None] = {
        "victim_prio": 4, "ring_count": count, "o1_owner": owner, "head_slot": pid % 16,
        "nested_drop_cnt": 0, "unwind_pending": 0, "victim_unwinding": 0, **extra}
    return Pt(pid, "P", (("f", "d"),), sigma, sig)


def test_homogeneous_group_is_one_class() -> None:
    part = refine([pt(i, "ok") for i in range(6)])
    assert len(part.classes) == 1 and part.classes[0].homogeneous and not part.splits


def test_split_on_the_separating_field() -> None:
    pts = [pt(i, "bad" if i % 2 else "ok", victim_prio=5 if i % 2 else 4) for i in range(8)]
    part = refine(pts)
    assert part.splits == {"victim_prio": 1}
    assert all(c.homogeneous for c in part.classes) and len(part.classes) == 2


def test_irreducible_group_is_reported() -> None:
    part = refine([pt(1, "ok", head_slot=3), pt(2, "bad", head_slot=3)])
    # identical sigma, different signature: no field separates them (not made homogeneous)
    assert len(part.irreducible) == 1


def test_every_point_is_in_exactly_one_class() -> None:
    pts = [pt(i, "bad" if i % 3 == 0 else "ok", victim_prio=4 + i % 3) for i in range(30)]
    part = refine(pts)
    members = sorted(m for c in part.classes for m in c.members)
    assert members == list(range(30))


def test_coarse_key_ignores_site_id_and_ring_values_inside_a_class() -> None:
    a, b = pt(1, "ok", count=3), pt(2, "ok", count=9)
    assert c0(a) == c0(b)  # both "middle"
    assert c0(a) != c0(pt(3, "ok", count=0))


def test_predict_matches_class_and_reports_unpredicted() -> None:
    part = refine([pt(i, "ok") for i in range(4)])
    assert predict(part, pt(9, "ok")) == "ok"
    assert predict(part, pt(9, "ok", owner="free")) is None  # different L: no class


def test_wilson_interval_brackets_the_proportion() -> None:
    lo, hi = wilson(80, 100)
    assert lo < 0.8 < hi and 0 <= lo and hi <= 1
    assert wilson(0, 0) == (0.0, 1.0)


def test_held_out_prediction_is_deterministic_and_perfect_on_separable_data() -> None:
    pts = [pt(i, "bad" if i % 2 else "ok", victim_prio=5 if i % 2 else 4) for i in range(40)]
    a = held_out_prediction(pts, splits=10)
    assert a == held_out_prediction(pts, splits=10)
    assert a.accuracy == 1.0 and a.predicted == a.held_out
    assert interesting(2, 40, a)
