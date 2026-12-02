"""V2' run driver and report (proposal 6.3): per-class pass rates, one-sided exact bounds, triage."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from math import comb
from pathlib import Path

from ppe.inject.equiv import (
    CLASS_NAME,
    SitePlan,
    SiteResult,
    Tools,
    find_tools,
    plans,
    run_pair,
)

MIN_SITES = {"P": 30, "X": 30, "Pd": 50, "E": 50}  # proposal 6.1
ALPHA = 0.05


def upper_bound(failures: int, n: int, alpha: float = ALPHA) -> float:
    """One-sided exact (Clopper-Pearson) upper confidence bound on the failure probability:
    the p at which P(X <= failures) = alpha for X ~ Binomial(n, p). 0 failures: 1 - alpha^(1/n)."""
    if n <= 0:
        return 1.0
    if failures >= n:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        cdf = sum(comb(n, i) * mid**i * (1 - mid) ** (n - i) for i in range(failures + 1))
        lo, hi = (mid, hi) if cdf > alpha else (lo, mid)
    return hi


def _one(args: tuple[Tools, SitePlan, Path]) -> SiteResult:
    t, plan, root = args
    return run_pair(t, plan, root / CLASS_NAME[plan.cls] / f"{plan.index:02d}")


def run_all(elf: Path, so: Path, root: Path, per_class: int | None = None,
            jobs: int = 4) -> list[SiteResult]:
    t = find_tools(elf, so)
    work = [(t, p, root) for ps in plans(elf).values() for p in ps[:per_class]]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(_one, work))


@dataclass(frozen=True)
class ClassStats:
    name: str
    sites: int  # distinct sites run
    natural: int  # natural trigger reached the very site and unwound
    passed: int
    bound: float  # one-sided 95% upper bound on the failure rate, this class alone
    field_rates: dict[str, tuple[int, int]]  # field -> (equal, compared)
    allowed: dict[str, int]  # field -> pairs that differ by an allowed difference
    triage: Counter[str]


def stats(results: list[SiteResult]) -> list[ClassStats]:
    out: list[ClassStats] = []
    for name in ("P", "Pd", "X", "E"):
        rs = [r for r in results if CLASS_NAME[r.cls] == name]
        rates: dict[str, tuple[int, int]] = {}
        allowed: Counter[str] = Counter()
        for r in rs:
            for f in r.fields:
                eq, n = rates.get(f.name, (0, 0))
                rates[f.name] = (eq + int(f.equal), n + 1)
                if not f.equal and f.allowed:
                    allowed[f.name] += 1
        passed = sum(r.passed for r in rs)
        out.append(ClassStats(name, len(rs), sum(r.natural_ok for r in rs), passed,
                              upper_bound(len(rs) - passed, len(rs)), rates, dict(allowed),
                              Counter(r.triage for r in rs if r.triage)))
    return out


def markdown(results: list[SiteResult], elf: Path) -> str:
    st = stats(results)
    head = ("Per site: a natural run (the trigger fires by itself) and an injected run (trigger "
            "disarmed, same first-stacklet size, panic forced at `dec(s)` of the Rev 8 inventory), "
            "compared at the unwind boundary (P, Pd) or the first landing pad (X, E).")
    cols = ("| class | required | sites run | natural trigger reached | pairs passing | failures "
            "| 95% upper bound on failure rate |")
    L = ["# V2' injection equivalence (proposal 6.1-6.3)", "",
         f"ELF: `{elf}` (firmware/src/equiv.rs, config B0, one site per run, QEMU icount only).",
         head, "", "## Pair counts and bounds", "", cols, "|---|---|---|---|---|---|---|"]
    for c in st:
        L.append(f"| {c.name} | {MIN_SITES[c.name]} | {c.sites} | {c.natural} | {c.passed} | "
                 f"{c.sites - c.passed} | {c.bound:.1%} |")
    note = ("Bounds are per class and never pooled (proposal 6.3). A bound applies only to the "
            "stratum of sites built here (distinct sites of one generated firmware), not to Hopter "
            "at large.")
    L += ["", note, "", "## Field-by-field match rates", ""]
    for c in st:
        L += [f"### {c.name}", "", "| field | equal | compared | allowed differences |", "|---|---|---|---|"]
        for name, (eq, n) in c.field_rates.items():
            L.append(f"| {name} | {eq} | {n} | {c.allowed.get(name, 0)} |")
        L.append("")
    L += ["## Divergences", ""]
    bad = [r for r in results if not r.passed]
    if not bad:
        L.append("None: every pair passed.")
    for r in bad:
        extra = "".join(f"; {e}" for e in r.errors)
        extra += "".join(f"; {f.name}: {f.detail[:120]}" for f in r.fields if not f.ok)
        L.append(f"- {CLASS_NAME[r.cls]} site {r.index:02d} `{r.func[:60]}`: {r.triage or 'fail'}{extra}")
    allowed = [(CLASS_NAME[r.cls], f) for r in results for f in r.fields if not f.equal and f.allowed]
    if allowed:
        L += ["", "Allowed differences observed (proposal 6.2):", ""]
        for (cname, what), k in sorted(Counter((cn, f.name + " | " + f.allowed) for cn, f in allowed).items()):
            L.append(f"- {cname}: {what} ({k} pairs)")
    return "\n".join(L) + "\n"
