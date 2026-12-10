# E1 record campaign: H1-H4

Dataset: `results/E1/points.jsonl` (sha256 `85d05cabcf64677e623b838d9e3eb6d538906b62638ecd39969559088767de80`), tool version `prereg-E1-v1`, freeze tag `prereg-E1-v1`. Tests as frozen in `docs/preregistration_E1.md`. QEMU counts are icount only; no timing claim.

## Points per cell

| cell | points | valid | oracle-invalid | failing | exposed reads | interleave shift |
|---|---|---|---|---|---|---|
| B0 | 31 | 30 | 1 | 30 | 0 | 12 |
| B0-deep | 37 | 36 | 1 | 36 | 0 | 12 |
| B0-hog | 31 | 30 | 1 | 30 | 0 | 12 |
| B0-hog-deep | 37 | 36 | 1 | 36 | 0 | 12 |
| B1c | 31 | 30 | 1 | 28 | 0 | 23 |
| B1c-deep | 37 | 36 | 1 | 34 | 0 | 29 |
| B1c-hog | 31 | 30 | 1 | 28 | 0 | 23 |
| B1c-hog-deep | 37 | 36 | 1 | 34 | 0 | 29 |
| B1r | 31 | 30 | 1 | 19 | 0 | 23 |
| B1r-deep | 37 | 36 | 1 | 19 | 0 | 29 |
| B1r-hog | 31 | 30 | 1 | 19 | 0 | 23 |
| B1r-hog-deep | 37 | 36 | 1 | 19 | 0 | 29 |

Planned points that did not run: 108 unreachable (the stop found another task or handler mode), 0 harness errors (listed in meta.json).

## H1: exposed O1 reads under B1c (confirmatory)

- valid B1c points: 132; exposed accepted reads: **0**
- zero exposures: one-sided exact 95% upper bound on the per-point rate 0.0224 (1 - 0.05^(1/132))
- falsifier (any exposed O1 read under B1c): **not met**
- paired B1c vs B1r (same function, offset, victim, hog, depth): 132 pairs; exposed under B1c only 0, under B1r only 0; exact two-sided sign test p = 1

## H2: inheritance under demotion

- **not measured**: the record has no per-task running intervals or unlock time; the compact trace logs context switches without the incoming task (plugin API v1 cannot read guest memory), so H_res and I_sched are not separable.

## H3: method power (resampling, 1000 resamples)

- failing signatures m = 4; H3 is **confirmatory** (needs m >= 3 with one signature at <= 10 points)

| signature | points | sites | expected points to first find |
|---|---|---|---|
| `[[], "", "hang", true, null]` | 272 | 252 | 1.5 |
| `[["L_repl", "R"], "", "none", true, false]` | 48 | 48 | 8.1 |
| `[["L_others", "L_repl", "R"], "", "hang", false, false]` | 8 | 8 | 44.1 |
| `[["L_others"], "", "hang", false, null]` | 4 | 4 | 79.4 |

| strategy | resamples missing >= 1 signature | Wilson 95% |
|---|---|---|
| hand-placed | 875/1000 (87.5%) | [0.853, 0.894] |
| random-10% | 802/1000 (80.2%) | [0.776, 0.826] |
| random-25% | 328/1000 (32.8%) | [0.300, 0.358] |
| random-50% | 72/1000 (7.2%) | [0.058, 0.090] |
| full | 0/1000 (0.0%) | [0.000, 0.004] |

- hand-placed misses a signature in every resample: False; random 25%: one-sided exact binomial p (H0: miss rate <= 5%) = 0; prediction supported: **False**

## Holm-Bonferroni (alpha = 0.05)

| hypothesis | p | adjusted p | rejected |
|---|---|---|---|
| H3 | 0 | 0 | True |
| H1 | 1 | 1 | False |

## H4: compression of the state-class abstraction (measurement)

- valid points 396, classes 22, ratio 0.056
- class sizes (largest first): [84, 60, 24, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12] ...
- non-homogeneous classes (identical sigma, different signature): 11
- held-out prediction (100 half splits): 19800/19800 matched, accuracy 0.666, Wilson 95% [0.660, 0.673], worst split 0.606
- preregistered reading: **descriptive finding**

Split fields:

- `victim_prio`: 1

## All signatures of valid points (exploratory)

| signature | points |
|---|---|
| `[[], "", "hang", true, null]` | 272 |
| `[[], "", "none", true, true]` | 64 |
| `[["L_repl", "R"], "", "none", true, false]` | 48 |
| `[["L_others", "L_repl", "R"], "", "hang", false, false]` | 8 |
| `[["L_others"], "", "hang", false, null]` | 4 |

## H1 read-exercised caveat (post hoc)

Added after the frozen analysis by `scripts/e1_regen_report.py`; the numbers above are unchanged.

- `s_read` is true by default at a point with no `o1_read_return` stop, so the H1 count above includes points where no read could be exposed.
- Consumer reads inside the critical window [S' entry, t3] were observed at 24 of 132 valid B1c points (24 reads in total).
- One-sided exact 95% upper bound on the per-point exposure rate: **0.1173** among the 24 read-exercised points, against 0.0224 unconditional (n = 132).
- B1r has no read-exercised point, so the paired B1c-vs-B1r test carries no information.
- Source: `results/E1_read_exposure_breakdown.json`.
