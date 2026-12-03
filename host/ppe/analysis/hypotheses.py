"""H1-H4 over an E1 dataset (proposal 2.4, 8; frozen in docs/preregistration_E1.md).

Every function reads stored `PointResult` rows only. Oracle-invalid points carry no verdict and
are excluded from every test; their count is reported per cell next to the tests.
"""
from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from math import ceil

from ppe.abstraction.partition import held_out_prediction, interesting, refine
from ppe.abstraction.report import valid_points
from ppe.analysis.stats import binom_tail_ge, sign_test, wilson, zero_count_upper
from ppe.campaign.cleanup import type_key
from ppe.campaign.e1 import PointResult

RESAMPLES = 1000
SEED = 2024  # frozen in the preregistration
FRACTIONS = (0.10, 0.25, 0.50)
H3_MIN_SIGNATURES = 3  # 2.4: H3 is confirmatory only if m >= 3 ...
H3_RARE_AT_MOST = 10  # ... with at least one signature at <= 10 points
H3_MISS_RATE = 0.05  # random 25% misses a signature in >= 5% of resamples
FAILING_TERMINALS = ("hang", "reset")


def valid(rows: Sequence[PointResult]) -> list[PointResult]:
    return [r for r in rows if r.omega.validity == "valid"]


def cell(r: PointResult) -> str:
    return f"{r.config}{'-hog' if r.hog else ''}{'-deep' if r.depth == 'deep' else ''}"


def failing(r: PointResult) -> bool:
    """A failing point (2.3): valid, with a violated predicate or a hang/reset terminal."""
    if r.omega.validity != "valid":
        return False
    violated: list[str] = json.loads(r.signature)[0]
    return bool(violated) or r.omega.t in FAILING_TERMINALS


def exposed(r: PointResult) -> bool:
    """H1's event: an accepted O1 read that violates the invariants (5.3)."""
    return r.omega.validity == "valid" and r.omega.s_read is False


# ---- H1 ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class H1:
    n: int  # valid B1c points
    exposed: int
    upper95: float | None  # one-sided exact upper bound on the per-point rate, when exposed == 0
    pairs: int  # B1c/B1r point pairs, both valid
    b1c_only: int  # pairs exposed under B1c only
    b1r_only: int
    p_sign: float  # exact two-sided sign test over the discordant pairs
    falsified: bool  # any exposed O1 read under B1c


def pair_key(r: PointResult) -> tuple[str, int, int, bool, str]:
    """The same point in another config: function (hash removed), offset, victim, hog, depth."""
    return (type_key(r.site_func), r.site_offset, r.victim_prio, r.hog, r.depth)


def h1(rows: Sequence[PointResult]) -> H1:
    b1c = [r for r in valid(rows) if r.config == "B1c"]
    b1r = {pair_key(r): r for r in valid(rows) if r.config == "B1r"}
    n_exp = sum(exposed(r) for r in b1c)
    pairs = [(r, b1r[pair_key(r)]) for r in b1c if pair_key(r) in b1r]
    plus = sum(exposed(c) and not exposed(r) for c, r in pairs)
    minus = sum(exposed(r) and not exposed(c) for c, r in pairs)
    return H1(len(b1c), n_exp, zero_count_upper(len(b1c)) if n_exp == 0 else None, len(pairs),
              plus, minus, sign_test(plus, minus), n_exp > 0)


# ---- H2 ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class H2:
    measured: bool
    reason: str


def h2(rows: Sequence[PointResult]) -> H2:
    """The H_res / I_sched split needs the victim's running intervals and the time of its
    unlock; the E1 record (`PointResult`) has neither, so H2 is reported as not measured."""
    del rows
    return H2(False, "the record has no per-task running intervals or unlock time; the compact "
                     "trace logs context switches without the incoming task (plugin API v1 "
                     "cannot read guest memory), so H_res and I_sched are not separable")


# ---- H3 ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Strategy:
    name: str
    misses_any: int  # resamples that miss at least one full-enumeration signature
    resamples: int
    lower: float  # Wilson 95% on misses_any / resamples
    upper: float
    detect: dict[str, float]  # per signature: share of resamples that find it


@dataclass(frozen=True)
class H3:
    signatures: dict[str, tuple[int, int]]  # failing signature -> (points, sites)
    confirmatory: bool
    strategies: list[Strategy]
    first_find: dict[str, float]  # expected points to the first hit in a random order
    hand_misses_every: bool
    p_random25: float  # one-sided exact binomial, H0: miss rate <= 5%
    supported: bool = field(default=False)


def _site(r: PointResult) -> tuple[str, str, int]:
    return (cell(r), r.site_func, r.site_offset)


def h3(rows: Sequence[PointResult], resamples: int = RESAMPLES, seed: int = SEED) -> H3:
    pts = valid(rows)
    fail = [r for r in pts if failing(r)]
    by_sig: dict[str, list[PointResult]] = defaultdict(list)
    for r in fail:
        by_sig[r.signature].append(r)
    sigs = {s: (len(rs), len({_site(r) for r in rs})) for s, rs in by_sig.items()}
    full = set(sigs)
    confirmatory = len(full) >= H3_MIN_SIGNATURES and any(n <= H3_RARE_AT_MOST
                                                          for n, _ in sigs.values())
    rng = random.Random(seed)
    by_cell: dict[str, list[PointResult]] = defaultdict(list)
    for r in pts:
        by_cell[cell(r)].append(r)
    by_task: dict[tuple[str, int], list[PointResult]] = defaultdict(list)
    for r in pts:
        by_task[(cell(r), r.victim_prio)].append(r)

    def run(name: str) -> Strategy:
        miss = 0
        found_count: Counter[str] = Counter()
        for _ in range(resamples):
            chosen = draw_points(name)
            found = {r.signature for r in chosen if failing(r)}
            miss += bool(full - found)
            found_count.update(found & full)
        lo, hi = wilson(miss, resamples)
        return Strategy(name, miss, resamples, lo, hi,
                        {s: found_count[s] / resamples for s in sorted(full)})

    def draw_points(name: str) -> list[PointResult]:
        if name == "hand-placed":
            out: list[PointResult] = []
            for rs in by_task.values():
                sites = sorted({(r.site_func, r.site_offset) for r in rs})
                pick = sites[rng.randrange(len(sites))]
                out += [r for r in rs if (r.site_func, r.site_offset) == pick]
            return out
        if name == "full":
            return pts
        frac = float(name.removeprefix("random-").removesuffix("%")) / 100
        out = []
        for rs in by_cell.values():
            out += rng.sample(rs, max(1, ceil(frac * len(rs))))
        return out

    names = ["hand-placed", *[f"random-{int(f * 100)}%" for f in FRACTIONS], "full"]
    strategies = [run(n) for n in names]
    n_all = len(pts)
    first = {s: (n_all + 1) / (n + 1) for s, (n, _) in sigs.items()}
    hand = strategies[0]
    r25 = next(s for s in strategies if s.name == "random-25%")
    p25 = binom_tail_ge(r25.misses_any, resamples, H3_MISS_RATE) if full else 1.0
    hand_every = bool(full) and hand.misses_any == resamples
    return H3(sigs, confirmatory, strategies, first, hand_every, p25,
              supported=hand_every and r25.lower >= H3_MISS_RATE)


# ---- H4 ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class H4:
    points: int
    classes: int
    ratio: float
    class_sizes: list[int]
    split_fields: list[tuple[str, int]]
    irreducible: int
    held_out: int
    predicted: int
    accuracy: float
    lower: float
    upper: float
    worst_split: float
    interesting: bool


def h4(rows: Sequence[PointResult]) -> H4:
    pts = valid_points(rows)
    part = refine(pts)
    pred = held_out_prediction(pts, 100)
    n = len(part.classes)
    return H4(len(pts), n, n / len(pts) if pts else 0.0,
              sorted((len(c.members) for c in part.classes), reverse=True),
              part.splits.most_common(), len(part.irreducible), pred.held_out, pred.predicted,
              pred.accuracy, pred.lower, pred.upper, pred.worst_split,
              interesting(n, len(pts), pred))
