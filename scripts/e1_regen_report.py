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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"
MARK = "## H1 read-exercised caveat (post hoc)"


def main() -> None:
    subprocess.run([sys.executable, str(ROOT / "scripts" / "e1_read_exposure.py")], check=True)
    b1c = json.loads((RES / "E1_read_exposure_breakdown.json").read_text())["policies"]["B1c"]
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "ppe.analysis.report", "--data",
                        str(RES / "E1" / "points.jsonl"), "--out", tmp], check=True, cwd=ROOT)
        report = Path(tmp, "E1_report.md").read_text()
        stats = json.loads(Path(tmp, "E1_stats.json").read_text())
        shutil.copy(Path(tmp, "E1_points.csv"), RES / "E1_points.csv")
    n, k = b1c["valid_points"], b1c["points_with_c_reads"]
    report = report.rstrip("\n") + f"""

{MARK}

Added after the frozen analysis by `scripts/e1_regen_report.py`; the numbers above are unchanged.

- `s_read` is true by default at a point with no `o1_read_return` stop, so the H1 count above includes points where no read could be exposed.
- Consumer reads inside the critical window [S' entry, t3] were observed at {k} of {n} valid B1c points ({b1c['total_c_reads']} reads in total).
- One-sided exact 95% upper bound on the per-point exposure rate: **{b1c['upper95_read_exercised']:.4f}** among the {k} read-exercised points, against {b1c['upper95_unconditional']:.4f} unconditional (n = {n}).
- B1r has no read-exercised point, so the paired B1c-vs-B1r test carries no information.
- Source: `results/E1_read_exposure_breakdown.json`.
"""
    stats["H1_read_exercised"] = {
        "n_valid": n, "n_read_exercised": k, "total_c_reads": b1c["total_c_reads"],
        "exposed": b1c["exposed_among_read_exercised"],
        "upper95_read_exercised": b1c["upper95_read_exercised"],
        "upper95_unconditional": b1c["upper95_unconditional"], "post_hoc": True}
    (RES / "E1_report.md").write_text(report)
    (RES / "E1_stats.json").write_text(json.dumps(stats, indent=1) + "\n")


if __name__ == "__main__":
    main()
