from __future__ import annotations

from math import comb, isclose
from pathlib import Path

from ppe.analysis.stats import binom_tail_ge, holm, quantiles, sign_test, wilson, zero_count_upper


def test_zero_count_upper_is_the_rule_of_three_for_large_n() -> None:
    assert isclose(zero_count_upper(1), 0.95)
    assert isclose(zero_count_upper(300), 1 - 0.05 ** (1 / 300))
    assert abs(zero_count_upper(1000) - 3 / 1000) < 2e-4
    assert zero_count_upper(0) == 1.0


def test_binomial_tail_matches_direct_sum() -> None:
    assert isclose(binom_tail_ge(0, 7, 0.3), 1.0)
    assert isclose(binom_tail_ge(7, 7, 0.5), 0.5 ** 7)
    assert isclose(binom_tail_ge(5, 10, 0.5), sum(comb(10, i) for i in range(5, 11)) / 1024)


def test_sign_test_two_sided_exact() -> None:
    assert sign_test(0, 0) == 1.0
    assert isclose(sign_test(6, 0), 2 * 0.5 ** 6)
    assert isclose(sign_test(0, 6), sign_test(6, 0))
    assert sign_test(3, 3) == 1.0


def test_wilson_contains_the_estimate_and_is_clamped() -> None:
    lo, hi = wilson(0, 10)
    assert lo == 0.0 and 0 < hi < 0.35
    lo, hi = wilson(50, 100)
    assert lo < 0.5 < hi
    assert wilson(0, 0) == (0.0, 1.0)


def test_holm_step_down() -> None:
    out = holm({"H1": 0.01, "H2": 0.04, "H3": 0.03})
    assert out["H1"] == (0.03, True)
    assert isclose(out["H3"][0], 0.06) and not out["H3"][1]
    assert not out["H2"][1]  # stops after the first non-rejection
    assert holm({"H1": 0.2})["H1"] == (0.2, False)


def test_quantiles_are_sample_values() -> None:
    assert quantiles([3.0, 1.0, 2.0]) == [1.0, 1.0, 2.0, 3.0, 3.0]
    assert quantiles([4.0, 1.0, 3.0, 2.0], (0.5,)) == [2.0]
    assert quantiles([]) == []


def test_last_insn_reads_the_last_complete_record(tmp_path: Path) -> None:
    import struct

    from ppe.qemu.memtrace import MAGIC, last_insn

    p = tmp_path / "t.trace"
    assert last_insn(p) is None
    rec = struct.Struct("<QIIBB")
    p.write_bytes(MAGIC + rec.pack(5, 1, 0, 4, 0) + rec.pack(9, 2, 0, 3, 4) + b"\x01\x02")
    assert last_insn(p) == 9
    p.write_bytes(MAGIC)
    assert last_insn(p) is None
