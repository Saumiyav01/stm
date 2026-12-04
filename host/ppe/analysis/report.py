"""results/E1_report.md, results/E1_stats.json and results/E1_points.csv from an E1 dataset.

`python -m ppe.analysis.report --data results/E1/points.jsonl --out results`
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from ppe.analysis.hypotheses import H1, H2, H3, H4, cell, exposed, failing, h1, h2, h3, h4
from ppe.analysis.stats import ALPHA, holm
from ppe.campaign.dryrun import load
from ppe.campaign.e1 import PointResult


def confirmatory_p(r1: H1, r3: H3) -> dict[str, float]:
    """The Holm family (2.4): H1 always; H3 only when its precondition holds; H2 is not measured."""
    out = {"H1": r1.p_sign}
    if r3.confirmatory:
        out["H3"] = r3.p_random25
    return out


def stats(rows: Sequence[PointResult]) -> dict[str, object]:
    r1, r2, r3, r4 = h1(rows), h2(rows), h3(rows), h4(rows)
    fam = confirmatory_p(r1, r3)
    return {"H1": asdict(r1), "H2": asdict(r2), "H3": asdict(r3), "H4": asdict(r4),
            "holm": {h: {"p_adj": p, "reject": rej} for h, (p, rej) in holm(fam, ALPHA).items()},
            "points": len(rows)}


def write_csv(rows: Sequence[PointResult], path: Path) -> None:
    cols = ["cell", "config", "hog", "depth", "site_func", "site_offset", "site_cls", "k",
            "victim_prio", "validity", "s_state", "s_read", "s_iso", "l_others", "l_repl", "r",
            "t", "signature", "failing", "exposed", "ctl_s_read", "interleave_shift"]
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            o = r.omega
            w.writerow([cell(r), r.config, r.hog, r.depth, r.site_func, r.site_offset, r.site_cls,
                        r.k, r.victim_prio, o.validity, o.s_state, o.s_read, o.s_iso, o.l_others,
                        o.l_repl, o.r, o.t, r.signature, failing(r), exposed(r), r.ctl_s_read,
                        r.interleave_shift])


def _pct(x: float) -> str:
    return f"{x:.1%}"


def markdown(rows: Sequence[PointResult], meta: dict[str, object], manifest: dict[str, object],
             r1: H1, r2: H2, r3: H3, r4: H4) -> str:
    cells: dict[str, list[PointResult]] = defaultdict(list)
    for r in rows:
        cells[cell(r)].append(r)
    fam = confirmatory_p(r1, r3)
    hm = holm(fam, ALPHA)
    L = ["# E1 record campaign: H1-H4", "",
         (f"Dataset: `results/E1/points.jsonl` (sha256 `{manifest.get('points.jsonl', '?')}`), "
          f"tool version `{manifest.get('tool_version', '?')}`, freeze tag "
          f"`{manifest.get('freeze_tag', '?')}`. Tests as frozen in "
          "`docs/preregistration_E1.md`. QEMU counts are icount only; no timing claim."), "",
         "## Points per cell", "",
         "| cell | points | valid | oracle-invalid | failing | exposed reads | interleave shift |",
         "|---|---|---|---|---|---|---|"]
    for c in sorted(cells):
        rs = cells[c]
        v = [r for r in rs if r.omega.validity == "valid"]
        L.append(f"| {c} | {len(rs)} | {len(v)} | {len(rs) - len(v)} | "
                 f"{sum(failing(r) for r in rs)} | {sum(exposed(r) for r in rs)} | "
                 f"{sum(r.interleave_shift is True for r in rs)} |")
    errs = meta.get("errors")
    n_err = len(errs) if isinstance(errs, list) else 0
    L += ["", (f"Planned points that did not run: {meta.get('unreachable', '?')} unreachable "
               f"(the stop found another task or handler mode), "
               f"{n_err} harness errors (listed in meta.json)."), ""]
    L += ["## H1: exposed O1 reads under B1c (confirmatory)", "",
          f"- valid B1c points: {r1.n}; exposed accepted reads: **{r1.exposed}**"]
    if r1.upper95 is not None:
        L.append(f"- zero exposures: one-sided exact 95% upper bound on the per-point rate "
                 f"{r1.upper95:.4f} (1 - 0.05^(1/{r1.n}))")
    L += [f"- falsifier (any exposed O1 read under B1c): **{'met' if r1.falsified else 'not met'}**",
          (f"- paired B1c vs B1r (same function, offset, victim, hog, depth): {r1.pairs} pairs; "
           f"exposed under B1c only {r1.b1c_only}, under B1r only {r1.b1r_only}; exact two-sided "
           f"sign test p = {r1.p_sign:.4g}"), ""]
    L += ["## H2: inheritance under demotion", "", f"- **not measured**: {r2.reason}.", ""]
    L += ["## H3: method power (resampling, " + str(r3.strategies[0].resamples if r3.strategies
                                                    else 0) + " resamples)", "",
          (f"- failing signatures m = {len(r3.signatures)}; H3 is "
           f"**{'confirmatory' if r3.confirmatory else 'exploratory'}** "
           "(needs m >= 3 with one signature at <= 10 points)"), "",
          "| signature | points | sites | expected points to first find |", "|---|---|---|---|"]
    for s, (n, k) in sorted(r3.signatures.items(), key=lambda kv: -kv[1][0]):
        L.append(f"| `{s}` | {n} | {k} | {r3.first_find[s]:.1f} |")
    L += ["", "| strategy | resamples missing >= 1 signature | Wilson 95% |", "|---|---|---|"]
    for st in r3.strategies:
        L.append(f"| {st.name} | {st.misses_any}/{st.resamples} ({_pct(st.misses_any / st.resamples)})"
                 f" | [{st.lower:.3f}, {st.upper:.3f}] |")
    L += ["", (f"- hand-placed misses a signature in every resample: {r3.hand_misses_every}; "
               f"random 25%: one-sided exact binomial p (H0: miss rate <= 5%) = {r3.p_random25:.4g};"
               f" prediction supported: **{r3.supported}**"), ""]
    L += ["## Holm-Bonferroni (alpha = 0.05)", "", "| hypothesis | p | adjusted p | rejected |",
          "|---|---|---|---|"]
    for h, (padj, rej) in hm.items():
        L.append(f"| {h} | {fam[h]:.4g} | {padj:.4g} | {rej} |")
    L += ["", "## H4: compression of the state-class abstraction (measurement)", "",
          f"- valid points {r4.points}, classes {r4.classes}, ratio {r4.ratio:.3f}",
          f"- class sizes (largest first): {r4.class_sizes[:20]}{' ...' if len(r4.class_sizes) > 20 else ''}",
          f"- non-homogeneous classes (identical sigma, different signature): {r4.irreducible}",
          (f"- held-out prediction (100 half splits): {r4.predicted}/{r4.held_out} matched, "
           f"accuracy {r4.accuracy:.3f}, Wilson 95% [{r4.lower:.3f}, {r4.upper:.3f}], worst split "
           f"{r4.worst_split:.3f}"),
          f"- preregistered reading: **{'interesting' if r4.interesting else 'descriptive finding'}**",
          "", "Split fields:", ""]
    L += [f"- `{f}`: {n}" for f, n in r4.split_fields] or ["- none"]
    sig_counts = Counter(r.signature for r in rows if r.omega.validity == "valid")
    L += ["", "## All signatures of valid points (exploratory)", "", "| signature | points |",
          "|---|---|"]
    L += [f"| `{s}` | {n} |" for s, n in sig_counts.most_common()]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=Path("results/E1/points.jsonl"))
    ap.add_argument("--out", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    rows = load(args.data)
    meta = json.loads((args.data.parent / "meta.json").read_text())
    man_p = args.data.parent / "manifest.json"
    manifest = json.loads(man_p.read_text()) if man_p.is_file() else {}
    r1, r2, r3, r4 = h1(rows), h2(rows), h3(rows), h4(rows)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "E1_stats.json").write_text(json.dumps(stats(rows), indent=1, default=str) + "\n")
    write_csv(rows, args.out / "E1_points.csv")
    (args.out / "E1_report.md").write_text(markdown(rows, meta, manifest, r1, r2, r3, r4))
    print(f"-> {args.out / 'E1_report.md'}")


if __name__ == "__main__":
    main()
