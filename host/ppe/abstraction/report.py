"""V7 measurements (proposal 3.3, 8; gate V7 of section 9) over a dry-run dataset."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence

from ppe.abstraction.partition import (
    FIELDS,
    Partition,
    Prediction,
    Pt,
    held_out_prediction,
    interesting,
    refine,
)
from ppe.campaign.e1 import PointResult

INVALID_BUDGET = 0.05  # proposal 5.1: at most 5% oracle-invalid points per cell


def to_pt(i: int, r: PointResult) -> Pt:
    kap = tuple(tuple(k) for k in r.kappa)
    return Pt(i, r.site_cls, kap, r.sigma, r.signature, f"{r.site_func}+{r.site_offset}")


def valid_points(rows: Sequence[PointResult]) -> list[Pt]:
    return [to_pt(i, r) for i, r in enumerate(rows) if r.omega.validity == "valid"]


def cell(r: PointResult) -> str:
    return f"{r.config}{'-hog' if r.hog else ''}{'-deep' if r.depth == 'deep' else ''}"


def representative_misses(part: Partition, pts: Sequence[Pt]) -> tuple[int, int]:
    """One representative (lowest pid) per class: (signatures of all points, of those found by a
    representative). A homogeneous class loses nothing; an irreducible one may."""
    by = {p.pid: p for p in pts}
    found = {by[min(c.members)].sig for c in part.classes}
    return len({p.sig for p in pts}), len(found)


def _key(r: PointResult) -> tuple[str, int, str, int]:
    return (r.site_func, r.site_offset, r.depth, r.victim_prio)


def schedule_check(rows: Sequence[PointResult]) -> dict[str, int]:
    """Proposal 4.2 on the Pass-2 timeline of the B1c points whose victim is S."""
    b1c = [r for r in rows if r.config == "B1c" and r.victim_prio == 4
           and r.omega.validity == "valid" and r.timeline.get("t3") is not None]
    overlap = [r for r in b1c if (e := r.timeline.get("s_prime_entry")) is not None
               and e < (r.timeline.get("t3") or 0)]
    with_read = [r for r in overlap if (r.timeline.get("c_reads") or 0) >= 1]
    pairs = longer = 0
    off = {_key(r): r for r in b1c if not r.hog}
    for r in b1c:
        o = off.get(_key(r))
        if r.hog and o is not None and None not in (r.timeline["t1"], r.timeline["t3"],
                                                    o.timeline["t1"], o.timeline["t3"]):
            pairs += 1
            longer += (r.timeline["t3"] or 0) - (r.timeline["t1"] or 0) \
                > (o.timeline["t3"] or 0) - (o.timeline["t1"] or 0)
    return {"b1c_s_points": len(b1c), "s_prime_before_t3": len(overlap),
            "c_read_in_window": len(with_read), "hog_pairs": pairs, "hog_longer": longer}


def markdown(rows: Sequence[PointResult], sites_static: dict[str, tuple[int, int, int, float]],
             unreachable: int) -> str:
    pts = valid_points(rows)
    invalid = [r for r in rows if r.omega.validity != "valid"]
    part = refine(pts)
    pred: Prediction = held_out_prediction(pts, 100)
    n_cls = len(part.classes)
    reps, found = representative_misses(part, pts)
    cells: dict[str, list[PointResult]] = defaultdict(list)
    for r in rows:
        cells[cell(r)].append(r)
    L = ["# V7: equivalence-class abstraction measurements (proposal 3.3)", "",
         (f"Dry run on `f10m`: {len(rows)} points run in {len(cells)} builds "
         f"({unreachable} planned points were not reached). Every point is five QEMU runs: "
         "Pass 1, Pass 2, a second Pass 2 and the stop-matched control with and without marker "
         "stops (`ppe.campaign.e1`). QEMU counts are icount only."), "",
         "## Integrity (proposal 5.1)", "",
         "| cell | points | oracle-invalid | rate | reasons |", "|---|---|---|---|---|"]
    for c in sorted(cells):
        rs = cells[c]
        bad = [r for r in rs if r.omega.validity != "valid"]
        why = Counter(x for r in bad for x in r.omega.invalid_reasons)
        L.append(f"| {c} | {len(rs)} | {len(bad)} | {len(bad) / len(rs):.1%} | "
                 f"{dict(why) or '-'} |")
    over = [c for c, rs in cells.items()
            if sum(r.omega.validity != "valid" for r in rs) / len(rs) > INVALID_BUDGET]
    L += ["", (f"Invalid points in total: {len(invalid)} of {len(rows)} "
          f"({len(invalid) / len(rows):.1%}). Cells over the preregistered 5% budget: "
          f"{sorted(over) or 'none'}. Invalid points are excluded from the partition and counted "
          "here; they are never scored."), "", "## Static classes of sites", "",
          ("Key: (class, in-drop flag, cleanup drops of the containing function). "
          "`reachable` = sites whose decision instruction the golden run executes."), "",
          "| build | sites | static classes | reduction |", "|---|---|---|---|"]
    for b, (n, k, _, red) in sorted(sites_static.items()):
        L.append(f"| {b} | {n} | {k} | {red:.1%} |")
    L += ["", "## Dynamic classes of points (valid points)", "",
          f"- points: {len(pts)}", f"- final classes: {n_cls}",
          f"- compression ratio (classes / points): {n_cls / len(pts):.3f}" if pts else "",
          (f"- classes that stayed non-homogeneous (identical sigma, different signature): "
          f"{len(part.irreducible)}"),
          f"- signatures in the dry run: {reps}; found by one representative per class: {found}",
          ("- state-vector fields NOT in the key because the harness has no verified location "
          "for them: Q (runnable tasks at or above the victim's priority, SysTick pending), "
          "live-guard depth, stacklet count"), "", ("Fields that forced splits, ranked "
          "(a field that forces many splits is a missing dimension of the coarse key):"), ""]
    for f, n in part.splits.most_common():
        L.append(f"- `{f}`: {n} splits")
    if not part.splits:
        L.append("- none: every coarse class was already signature-homogeneous")
    L += ["", f"Fields offered to refinement, in tie-break order: {', '.join(FIELDS)}.", "",
          "## Held-out prediction (100 random half splits)", "",
          f"- held-out points over all splits: {pred.held_out}; matched by a class: {pred.predicted} "
          f"({pred.predicted / pred.held_out:.1%}); unpredicted: {pred.held_out - pred.predicted}"
          if pred.held_out else "- no held-out points",
          (f"- accuracy on matched points: {pred.accuracy:.3f}, Wilson 95% [{pred.lower:.3f}, "
          f"{pred.upper:.3f}]; worst single split {pred.worst_split:.3f}"),
          ("- the 100 splits reuse the same points, so the pooled interval is optimistic; the "
          "worst split is the honest floor"), "",
          ("Preregistered reading (3.3, wording only, not a gate): 'interesting' if the lower "
          f"Wilson bound is at least 80% and classes are at most 20% of points. Here: "
          f"**{'interesting' if interesting(n_cls, len(pts), pred) else 'descriptive finding'}**."),
          "", "## Failure signatures", "", "| signature | points | sites |", "|---|---|---|"]
    by_sig: dict[str, list[Pt]] = defaultdict(list)
    for p in pts:
        by_sig[p.sig].append(p)
    for sig, ps in sorted(by_sig.items(), key=lambda kv: -len(kv[1])):
        L.append(f"| `{sig}` | {len(ps)} | {len({p.site for p in ps})} |")
    cov = [r for r in rows if r.v2p_covered]
    L += ["", "## Injection-rule coverage", "",
          (f"{len(cov)} of {len(rows)} points use a rule that gate V2' validated (P and Pd on "
          "`svc` prologues, X and E on `call` sites); the rest are tail calls and predicated "
          "calls, whose rule (a tail call keeps the caller's LR) was not validated."), "",
          "## Schedule check (proposal 4.2, Pass-2 timeline, B1c points whose victim is S)", ""]
    sc = schedule_check(rows)
    L += [f"- B1c points with victim S: {sc['b1c_s_points']}",
          f"- S' entry before t3 (overlap occurs): {sc['s_prime_before_t3']}",
          f"- of those, a consumer read began between S' entry and t3: {sc['c_read_in_window']}",
          (f"- paired points, hog on vs off: {sc['hog_pairs']}; with t3 - t1 longer under the "
          f"hog: {sc['hog_longer']}")]
    return "\n".join(L) + "\n"
