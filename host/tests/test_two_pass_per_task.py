"""ADR-006: marker order is checked within each task; cross-task interleaving is only measured."""
from __future__ import annotations

import pytest

from ppe.campaign.e1 import task_of
from ppe.oracle.replay import Marker, MarkerEvent
from ppe.oracle.two_pass import interleaving_shift, invalid_reasons, per_task
from ppe.qemu.memtrace import EventKind, TraceRecord

MARKERS = [Marker("o1_read_entry", 0x100), Marker("o1_read_return", 0x104),
           Marker("o1_ckpt", 0x108), Marker("s_ckpt", 0x200, stop=False)]


def site(insn: int, pc: int) -> TraceRecord:
    return TraceRecord(insn, pc, 0, EventKind.SITE, 0)


def events() -> list[MarkerEvent]:
    return [MarkerEvent(n, 1, i) for i, n in enumerate(("o1_read_entry", "o1_read_return",
                                                         "o1_ckpt"))]


P1 = [site(100, 0x100), site(200, 0x104), site(300, 0x108), site(5000, 0x200)]
# Pass-2 stops moved S's checkpoint one tick earlier, before C's checkpoint (FACT-TICKSTOP)
SHIFTED = [site(100, 0x100), site(250, 0x104), site(280, 0x200), site(400, 0x108)]
# within C the return comes before the entry
SWAPPED = [site(100, 0x104), site(250, 0x100), site(400, 0x108), site(5000, 0x200)]


def test_cross_task_shift_is_valid_and_measured() -> None:
    tasks = task_of(5)
    assert invalid_reasons(MARKERS, events(), P1, SHIFTED, SHIFTED, True, tasks) == []
    assert interleaving_shift(MARKERS, P1, SHIFTED)
    assert not interleaving_shift(MARKERS, P1, P1)


def test_global_rule_without_task_map_is_unchanged() -> None:
    assert invalid_reasons(MARKERS, events(), P1, SHIFTED, SHIFTED, True) == ["marker-order"]


def test_order_change_within_a_task_is_invalid() -> None:
    assert invalid_reasons(MARKERS, events(), P1, SWAPPED, SWAPPED, True, task_of(4)) == [
        "marker-order"]


def test_non_repeatable_still_compares_the_global_sequence() -> None:
    again = [site(r.insn + 1, r.pc) for r in SHIFTED]
    assert invalid_reasons(MARKERS, events(), P1, SHIFTED, again, True, task_of(5)) == [
        "non-repeatable"]


def test_t3_is_its_own_group_and_unknown_markers_fail() -> None:
    assert task_of(4)["t3"] == task_of(5)["t3"] == "unwind"
    # B1c: the replacement S' checkpoints before the old S's unwind lands (scratch/op_B1c_pd.log)
    p1 = [(1, "s_ckpt"), (2, "t3"), (3, "s_ckpt")]
    p2 = [(1, "s_ckpt"), (2, "s_ckpt"), (3, "t3")]
    assert per_task(p1, task_of(4)) == per_task(p2, task_of(4))
    with pytest.raises(ValueError):
        task_of(7)
    assert per_task([(1, "s_ckpt"), (2, "o1_ckpt"), (3, "s_ckpt")], task_of(4)) == {
        "S": ["s_ckpt", "s_ckpt"], "C": ["o1_ckpt"]}
    with pytest.raises(ValueError):
        per_task([(1, "nope")], task_of(4))
