"""Adaptive state-class abstraction (proposal 3.3): coarse key, refinement, compression, prediction.

Pure functions on plain values: a point is its site class, its continuation signature kappa, its
raw sigma fields and its failure signature (2.3). Nothing here reads a run.
"""
from __future__ import annotations

import random
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import log2, sqrt

SigmaVal = int | str | None
# Raw sigma fields refinement may split on, in the fixed tie-break order of 3.3.
FIELDS: tuple[str, ...] = ("victim_prio", "victim_state", "victim_inherited", "nested_drop_cnt",
                           "unwind_pending", "victim_unwinding", "o1_owner", "ring_count",
                           "head_slot", "tail_slot")
N_SLOTS = 16
WILSON_Z = 1.959964  # two-sided 95%
INTERESTING_ACCURACY = 0.80  # 3.3: lower Wilson bound
INTERESTING_CLASSES = 0.20  # 3.3: classes / points
Kappa = tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Pt:
    pid: int
    cls: str  # site class c (P, Pd, E, X)
    kappa: Kappa  # continuation signature (3.2)
    sigma: Mapping[str, SigmaVal]
    sig: str  # failure signature (2.3)
    site: str = ""  # reporting only: site_id stays off the key (3.3)


Key = tuple[str, Kappa, str, str, str]


def count_class(n: int) -> str:
    return "empty" if n == 0 else ("full" if n >= N_SLOTS else "middle")


def phase(p: Pt) -> str:
    """phi: run, drop(d), unwinding or pending (3.3)."""
    s = p.sigma
    if s.get("victim_unwinding"):
        return "unwinding"
    if s.get("unwind_pending"):
        return "pending"
    return "drop" if s.get("nested_drop_cnt") else "run"


def c0(p: Pt) -> Key:
    """C0(p) = (c, kappa, L, phi, eps). Q (runnable tasks at or above the victim's priority, SysTick
    pending) is not part of the key: the harness has no verified location for them (FACT-OFF
    covers one Task, not the run queue)."""
    n = p.sigma.get("ring_count")
    return (p.cls, p.kappa, str(p.sigma.get("o1_owner")), phase(p),
            count_class(n) if isinstance(n, int) else "?")


def entropy(sigs: Sequence[str]) -> float:
    n = len(sigs)
    return -sum(c / n * log2(c / n) for c in Counter(sigs).values())


def gain(group: Sequence[Pt], name: str) -> float:
    parts: dict[SigmaVal, list[str]] = {}
    for p in group:
        parts.setdefault(p.sigma.get(name), []).append(p.sig)
    rest = sum(len(v) / len(group) * entropy(v) for v in parts.values())
    return entropy([p.sig for p in group]) - rest


@dataclass(frozen=True)
class StateClass:
    key: Key
    conds: tuple[tuple[str, SigmaVal], ...]  # sigma splits applied, in order
    members: tuple[int, ...]  # pids
    sig: str  # majority signature of the members
    homogeneous: bool

    def matches(self, p: Pt) -> bool:
        return c0(p) == self.key and all(p.sigma.get(f) == v for f, v in self.conds)


@dataclass
class Partition:
    classes: list[StateClass] = field(default_factory=list)
    splits: Counter[str] = field(default_factory=Counter)  # sigma field -> number of splits it forced

    @property
    def irreducible(self) -> list[StateClass]:
        return [c for c in self.classes if not c.homogeneous]


def _majority(sigs: Sequence[str]) -> str:
    return Counter(sigs).most_common(1)[0][0]


def refine(points: Sequence[Pt], fields: Sequence[str] = FIELDS) -> Partition:
    """Group by C0, then split every inhomogeneous group on the field of greatest information gain
    (ties: fixed field order) until each is signature-homogeneous. A group whose members share all
    sigma fields but still differ in signature stays as one non-homogeneous class (reported)."""
    out = Partition()
    groups: dict[Key, list[Pt]] = {}
    for p in points:
        groups.setdefault(c0(p), []).append(p)

    def go(key: Key, group: list[Pt], conds: tuple[tuple[str, SigmaVal], ...]) -> None:
        sigs = {p.sig for p in group}
        best: str | None = None
        if len(sigs) > 1:
            scored = [(gain(group, f), -i, f) for i, f in enumerate(fields)
                      if len({p.sigma.get(f) for p in group}) > 1]
            if scored and max(scored)[0] > 0:
                best = max(scored)[2]
        if best is None:
            out.classes.append(StateClass(key, conds, tuple(p.pid for p in group),
                                          _majority([p.sig for p in group]), len(sigs) == 1))
            return
        out.splits[best] += 1
        parts: dict[SigmaVal, list[Pt]] = {}
        for p in group:
            parts.setdefault(p.sigma.get(best), []).append(p)
        for v in sorted(parts, key=repr):
            go(key, parts[v], (*conds, (best, v)))

    for key in sorted(groups, key=repr):
        go(key, groups[key], ())
    return out


def predict(part: Partition, p: Pt) -> str | None:
    """Signature of the class that matches `p`; None = unpredicted (no class matches)."""
    for c in part.classes:
        if c.matches(p):
            return c.sig
    return None


def wilson(k: int, n: int, z: float = WILSON_Z) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


@dataclass(frozen=True)
class Prediction:
    splits: int
    held_out: int  # held-out points over all splits
    predicted: int  # of those, matched by some class
    correct: int
    accuracy: float  # correct / predicted
    lower: float  # Wilson 95% bounds on the accuracy
    upper: float
    worst_split: float  # lowest per-split accuracy


def held_out_prediction(points: Sequence[Pt], splits: int = 100, seed: int = 8) -> Prediction:
    """Build the partition on a random half, predict the other half (3.3), repeated `splits` times.
    The splits reuse the same points, so the pooled Wilson interval is narrower than independent
    data would give; the per-split minimum is reported next to it."""
    rng = random.Random(seed)
    ids = list(range(len(points)))
    held = pred = ok = 0
    worst = 1.0
    for _ in range(splits):
        rng.shuffle(ids)
        half = len(ids) // 2
        train = [points[i] for i in ids[:half]]
        test = [points[i] for i in ids[half:]]
        part = refine(train)
        guesses = [(predict(part, p), p.sig) for p in test]
        got = [(g, s) for g, s in guesses if g is not None]
        held += len(test)
        pred += len(got)
        right = sum(g == s for g, s in got)
        ok += right
        if got:
            worst = min(worst, right / len(got))
    lo, hi = wilson(ok, pred)
    return Prediction(splits, held, pred, ok, ok / pred if pred else 0.0, lo, hi,
                      worst if pred else 0.0)


def interesting(n_classes: int, n_points: int, pred: Prediction) -> bool:
    """The preregistered reading of 3.3 (wording only, not a gate)."""
    return (pred.lower >= INTERESTING_ACCURACY
            and n_classes <= INTERESTING_CLASSES * n_points)
