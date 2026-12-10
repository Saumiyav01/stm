"""H4 baselines on the E1 record: the same 100 half splits (seed 8) as the frozen H4 test, scored
against a majority-class predictor and a coarse static predictor. Read-only: imports the frozen
ppe.abstraction code, changes nothing, writes results/E1_h4_baselines.json. Run with host/.venv."""
from __future__ import annotations

import json
import random
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

from ppe.abstraction.partition import Pt, held_out_prediction
from ppe.abstraction.report import valid_points
from ppe.campaign.dryrun import load

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "E1_h4_baselines.json"
SPLITS, SEED = 100, 8


def baseline(pts: Sequence[Pt], key: Callable[[Pt], object]) -> tuple[int, int, float]:
    """Pooled correct, tested, and worst per-split accuracy; unseen keys fall back to the majority."""
    rng = random.Random(SEED)
    ids = list(range(len(pts)))
    ok = tot = 0
    worst = 1.0
    for _ in range(SPLITS):
        rng.shuffle(ids)
        half = len(ids) // 2
        train, test = [pts[i] for i in ids[:half]], [pts[i] for i in ids[half:]]
        major = Counter(p.sig for p in train).most_common(1)[0][0]
        table: dict[object, Counter[str]] = {}
        for p in train:
            table.setdefault(key(p), Counter())[p.sig] += 1
        right = sum((table[key(p)].most_common(1)[0][0] if key(p) in table else major) == p.sig
                    for p in test)
        ok, tot, worst = ok + right, tot + len(test), min(worst, right / len(test))
    return ok, tot, worst


def main() -> None:
    rows = load(ROOT / "results" / "E1" / "points.jsonl")
    pts = valid_points(rows)
    pred = held_out_prediction(pts, SPLITS, SEED)
    res: dict[str, object] = {
        "valid_points": len(pts), "splits": SPLITS, "seed": SEED, "train_per_split": len(pts) // 2,
        "test_per_split": len(pts) - len(pts) // 2,
        "frozen_abstraction": {"correct": pred.correct,
                               "accuracy": pred.accuracy, "worst_split": pred.worst_split,
                               "wilson95": [pred.lower, pred.upper]},
        "signature_counts": dict(Counter(p.sig for p in pts).most_common()),
    }
    for name, key in (("majority_class", lambda p: ""),
                      ("coarse_static_class_kappa", lambda p: (p.cls, p.kappa))):
        ok, tot, worst = baseline(pts, key)
        res[name] = {"correct": ok, "tested": tot, "accuracy": ok / tot, "worst_split": worst}
    res["chance_uniform_over_signatures"] = 1 / len({p.sig for p in pts})
    OUT.write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    main()
