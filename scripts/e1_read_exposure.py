"""Read-only post-hoc breakdown of S_read exposure in the E1 record.

Reads results/E1/points.jsonl and writes results/E1_read_exposure_breakdown.json. It changes
no frozen file and re-runs nothing. `timeline.c_reads` counts consumer reads that began between
the replacement's entry and t3, so it measures only the critical window, not every return stop.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POINTS = ROOT / "results" / "E1" / "points.jsonl"
OUT = ROOT / "results" / "E1_read_exposure_breakdown.json"
POLICIES = ("B0", "B1c", "B1r")


def upper95(n: int) -> float | None:
    """One-sided exact (Clopper-Pearson) 95% upper bound on a rate with 0 events in n trials."""
    return None if n == 0 else 1.0 - 0.05 ** (1.0 / n)


def main() -> None:
    rows = [json.loads(line) for line in POINTS.read_text().splitlines() if line]
    out: dict[str, dict[str, object]] = {}
    for pol in POLICIES:
        valid = [r for r in rows if r["config"] == pol and r["omega"]["validity"] == "valid"]
        exposed = sum(1 for r in valid if r["omega"]["s_read"] is False)
        entry = [r for r in valid if r["timeline"]["s_prime_entry"] is not None]
        read = [r for r in valid if (r["timeline"]["c_reads"] or 0) > 0]
        exposed_read = sum(1 for r in read if r["omega"]["s_read"] is False)
        out[pol] = {
            "valid_points": len(valid),
            "exposed_points": exposed,
            "s_prime_entry_seen": len(entry),
            "points_with_c_reads": len(read),
            "total_c_reads": sum(int(r["timeline"]["c_reads"] or 0) for r in valid),
            "exposed_among_read_exercised": exposed_read,
            "upper95_unconditional": upper95(len(valid)) if exposed == 0 else None,
            "upper95_read_exercised": upper95(len(read)) if exposed_read == 0 else None,
        }
    b1c, b1r = out["B1c"], out["B1r"]
    n_valid, n_read = int(str(b1c["valid_points"])), int(str(b1c["points_with_c_reads"]))
    contingency = {
        "n_b1c_valid_points": n_valid,
        "n_b1c_s_prime_seen": b1c["s_prime_entry_seen"],
        # the record keeps no per-point count of o1_read_return stops: not derivable from points.jsonl
        "n_b1c_with_return_stop": None,
        "n_b1c_with_return_stop_note": "not recorded: points.jsonl has no per-point count of "
                                       "o1_read_return stops; only c_reads in [S' entry, t3]",
        "n_b1c_read_exercised": n_read,
        "n_b1c_exposed": b1c["exposed_points"],
        "upper_bound_read_exercised": b1c["upper95_read_exercised"],
        "upper_bound_unconditional": b1c["upper95_unconditional"],
        "b1r_read_exercised": b1r["points_with_c_reads"],
        "paired_test_status": "uninformative" if b1r["points_with_c_reads"] == 0 else "informative",
        "b1c_2x2": {"read_exercised": {"n": n_read, "exposed": b1c["exposed_among_read_exercised"]},
                    "not_exercised": {"n": n_valid - n_read,
                                      "exposed": int(str(b1c["exposed_points"]))
                                      - int(str(b1c["exposed_among_read_exercised"]))}},
    }
    OUT.write_text(json.dumps({
        "source": "results/E1/points.jsonl",
        "note": "c_reads counts reads in [S' entry, t3] only; s_read covers all return stops.",
        **contingency, "policies": out}, indent=1) + "\n")


if __name__ == "__main__":
    main()
