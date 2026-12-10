"""Regenerate results/E1_report.md and results/E1_stats.json with the read-exercised H1 caveat.

The frozen generator (ppe.analysis.report) runs unchanged into a scratch directory; this script
then appends a post-hoc section to the report and an `H1_read_exercised` key to the stats, from
results/E1_read_exposure_breakdown.json. results/E1/ is read, never written.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"
MARK = "## H1 read-exercised caveat (post hoc)"


def h3_denominators(rows: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [r for r in rows if r["omega"]["validity"] == "valid"]
    sig: Counter[str] = Counter(r["signature"] for r in valid)
    by_cfg: dict[str, Counter[str]] = {}
    for r in valid:
        by_cfg.setdefault(r["config"], Counter())[r["signature"]] += 1
    failing = {k: v for k, v in sig.items() if not k.startswith('[[], "", "none"')}
    return {"executed": len(rows), "valid": len(valid), "oracle_invalid": len(rows) - len(valid),
            "builds": len({r["build_id"] for r in rows}), "signature_points": dict(sig),
            "failing_signature_points": failing, "by_policy": {k: dict(v) for k, v in by_cfg.items()}}


def main() -> None:
    subprocess.run([sys.executable, str(ROOT / "scripts" / "e1_read_exposure.py")], check=True)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "e1_h4_baselines.py")], check=True)
    h4b = json.loads((RES / "E1_h4_baselines.json").read_text())
    rows = [json.loads(x) for x in (RES / "E1" / "points.jsonl").read_text().splitlines() if x]
    h3d = h3_denominators(rows)
    b1c = json.loads((RES / "E1_read_exposure_breakdown.json").read_text())["policies"]["B1c"]
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "ppe.analysis.report", "--data",
                        str(RES / "E1" / "points.jsonl"), "--out", tmp], check=True, cwd=ROOT)
        report = Path(tmp, "E1_report.md").read_text()
        stats = json.loads(Path(tmp, "E1_stats.json").read_text())
        shutil.copy(Path(tmp, "E1_points.csv"), RES / "E1_points.csv")
    n, k = b1c["valid_points"], b1c["points_with_c_reads"]
    b1r_k = json.loads((RES / "E1_read_exposure_breakdown.json").read_text())["policies"]["B1r"]["points_with_c_reads"]
    c = json.loads((RES / "E1_read_exposure_breakdown.json").read_text())["b1c_2x2"]
    sp = h3d["signature_points"]
    fp = h3d["failing_signature_points"]
    maj, cs, fr = h4b["majority_class"], h4b["coarse_static_class_kappa"], h4b["frozen_abstraction"]
    report = report.rstrip("\n") + f"""

{MARK}

Added after the frozen analysis by `scripts/e1_regen_report.py`; every number above is unchanged. Protocol and traceability: `results/E1_protocol_addendum.md`.

**H1 is a bounded non-falsification, not a demonstration of safety.** No exposed read was found, and the bound that matters is the read-exercised one.

| B1c valid points | exposed | not exposed |
|---|---|---|
| read-exercised (a consumer read began in [S' entry, t3]) | {c['read_exercised']['exposed']} / {c['read_exercised']['n']} | {c['read_exercised']['n'] - c['read_exercised']['exposed']} |
| not exercised | {c['not_exercised']['exposed']} / {c['not_exercised']['n']} | {c['not_exercised']['n'] - c['not_exercised']['exposed']} |

- One-sided exact 95% upper bound on the per-point exposure rate: **{b1c['upper95_read_exercised']:.4f}** over the {k} read-exercised points, {b1c['upper95_unconditional']:.4f} unconditional (n = {n}). Of the {n} points, S' entry was seen at {b1c['s_prime_entry_seen']}.
- B1r has {b1r_k} read-exercised points, so the paired B1c-vs-B1r test (0 vs 0, p = 1) carries no information.
- Terminology: `S_read` is the oracle predicate over **all** `o1_read_return` stops of the Pass-2 run. It is true by default when there is none. `c_reads` (timeline) counts only reads that began inside [S' entry, t3], the window where the B1c claim is at risk. "Read-exercised" means `c_reads > 0`. The record keeps no per-point count of return stops, so the number of points with at least one return stop is not derivable from `points.jsonl` (`n_b1c_with_return_stop` is null in the breakdown file).
- The preregistered falsifier is an accepted read at `o1_read_return` with Inv_o violated at a valid B1c point. It was not met; the seeded-bug control (V8-lite) shows the oracle can raise it (4 of 14 valid seeded B1c points, all with `interleave_shift`).

## H3 denominators (post hoc restatement)

- {h3d['executed']} points executed in {h3d['builds']} builds, {h3d['valid']} valid, {h3d['oracle_invalid']} oracle-invalid (excluded); 108 planned points were unreachable.
- Points per signature among the {h3d['valid']} valid points: {'; '.join(f'`{key}` {val}' for key, val in sp.items())}.
- The 4 failing signatures cover {sum(fp.values())} of {h3d['valid']} valid points; the non-failing `none` signature covers {h3d['valid'] - sum(fp.values())}.
- Miss rates over 1000 resamples (in the table above): hand-placed 87.5%, random-10% 80.2%, random-25% 32.8%, random-50% 7.2%, full 0%.

## H4 baselines (post hoc, same 100 half splits, seed 8, {h4b['train_per_split']} train / {h4b['test_per_split']} test points per split)

| predictor | held-out accuracy | worst split |
|---|---|---|
| frozen state-class abstraction | {fr['accuracy']:.3f} (Wilson [{fr['wilson95'][0]:.3f}, {fr['wilson95'][1]:.3f}]) | {fr['worst_split']:.3f} |
| majority signature of the training half | {maj['accuracy']:.3f} | {maj['worst_split']:.3f} |
| coarse static key (site class, kappa) | {cs['accuracy']:.3f} | {cs['worst_split']:.3f} |
| uniform chance over {len(sp)} signatures | {h4b['chance_uniform_over_signatures']:.3f} | |

The abstraction does **not** beat the majority-class or the coarse static predictor on pooled held-out accuracy. H4 stays a descriptive finding: it supports neither a claim that the abstraction predicts outcomes nor that static classes suffice. The 11 non-homogeneous classes (identical recorded state, different signature) show that the recorded state vector omits something that decides the outcome (Q, guard depth and stacklets are not recorded).

## Scope of V5 on f10m

V5 (`validation/test_V5_oracle.py`) is validated on the f10 builds. The f10m builds are gated by `validation/test_V1_f10m.py` (boot determinism, inventory, baseline bytes), the two-pass oracle gates V3' and P8a, `validation/test_V8_lite.py` (positive and negative controls on f10m) and `validation/test_E1_record.py` (the record is self-consistent, and every no-fault control had `S_read` true). V5 itself was not re-run on f10m.
"""
    stats["H3_denominators"] = h3d
    stats["H4_baselines"] = h4b
    stats["H1_read_exercised"] = {
        "n_valid": n, "n_read_exercised": k, "total_c_reads": b1c["total_c_reads"],
        "exposed": b1c["exposed_among_read_exercised"],
        "upper95_read_exercised": b1c["upper95_read_exercised"],
        "upper95_unconditional": b1c["upper95_unconditional"], "post_hoc": True}
    (RES / "E1_report.md").write_text(report)
    (RES / "E1_stats.json").write_text(json.dumps(stats, indent=1) + "\n")


if __name__ == "__main__":
    main()
