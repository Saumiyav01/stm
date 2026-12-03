from __future__ import annotations

from ppe.analysis.hypotheses import failing, h1, h3
from ppe.campaign.e1 import PointResult, signature
from ppe.schemas.models import Omega

BID = "0" * 64


def row(config: str, func: str, k: int, s_read: bool, s_state: bool = True, hog: bool = False,
        valid: bool = True) -> PointResult:
    if valid:
        o = Omega(build_id=BID, tool_version="t", s_state=s_state, s_read=s_read, s_iso=True,
                  l_others=True, l_repl=None if config == "B0" else True, d_out=None, m_dl=None,
                  r=None, t="none", validity="valid", invalid_reasons=[])
    else:
        o = Omega(build_id=BID, tool_version="t", s_state=None, s_read=None, s_iso=None,
                  l_others=None, l_repl=None, d_out=None, m_dl=None, r=None, t="none",
                  validity="oracle-invalid", invalid_reasons=["determinism"])
    first = "" if s_read and s_state else ("O1.copyout" if not s_read else "O1.tail")
    return PointResult(
        build_id=BID, config=config, hog=hog, depth="shallow", site_func=func, site_offset=18,
        site_cls="P", in_drop=False, via="svc", v2p_covered=True, dec=0, k=k, victim_prio=4,
        omega=o, first_violation=first, signature=signature(o, first), timeline={}, sigma={},
        kappa=[], wall_s=0.0)


def test_h1_zero_exposure_reports_the_exact_bound() -> None:
    rows = [row("B1c", f"_ZN1f{i}17h0123456789abcdefE", 1, True) for i in range(10)]
    rows += [row("B1r", f"_ZN1f{i}17hfedcba9876543210E", 1, True) for i in range(10)]
    r = h1(rows)
    assert r.n == 10 and r.exposed == 0 and not r.falsified
    assert r.upper95 is not None and abs(r.upper95 - (1 - 0.05 ** 0.1)) < 1e-12
    assert r.pairs == 10  # the hash suffix differs between builds and is removed for pairing
    assert r.p_sign == 1.0


def test_h1_counts_exposure_and_ignores_invalid_points() -> None:
    rows = [row("B1c", "_ZN1a17h0123456789abcdefE", 1, False),
            row("B1r", "_ZN1a17h0123456789abcdefE", 1, True),
            row("B1c", "_ZN1b17h0123456789abcdefE", 1, False, valid=False)]
    r = h1(rows)
    assert r.n == 1 and r.exposed == 1 and r.falsified and r.upper95 is None
    assert (r.b1c_only, r.b1r_only) == (1, 0)


def test_h3_full_enumeration_finds_everything_and_rare_signatures_are_missed() -> None:
    rows = [row("B1c", f"_ZN1f{i}17h0123456789abcdefE", 1, True) for i in range(40)]
    rows += [row("B1c", "_ZN4rare17h0123456789abcdefE", 1, False)]
    rows += [row("B1c", "_ZN5state17h0123456789abcdefE", 1, True, s_state=False)]
    assert sum(failing(r) for r in rows) == 2
    r = h3(rows, resamples=200)
    assert len(r.signatures) == 2 and not r.confirmatory  # m < 3
    full = next(s for s in r.strategies if s.name == "full")
    assert full.misses_any == 0 and all(v == 1.0 for v in full.detect.values())
    r10 = next(s for s in r.strategies if s.name == "random-10%")
    assert r10.misses_any > 0
    assert h3(rows, resamples=200) == r  # seeded: reproducible
