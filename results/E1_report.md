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

Added after the frozen analysis by `scripts/e1_regen_report.py`; every number above is unchanged. Protocol and traceability: `results/E1_protocol_addendum.md`.

**H1 is a bounded non-falsification, not a demonstration of safety.** No exposed read was found, and the bound that matters is the read-exercised one.

| B1c valid points | exposed | not exposed |
|---|---|---|
| read-exercised (a consumer read began in [S' entry, t3]) | 0 / 24 | 24 |
| not exercised | 0 / 108 | 108 |

- One-sided exact 95% upper bound on the per-point exposure rate: **0.1173** over the 24 read-exercised points, 0.0224 unconditional (n = 132). Of the 132 points, S' entry was seen at 60.
- B1r has 0 read-exercised points, so the paired B1c-vs-B1r test (0 vs 0, p = 1) carries no information.
- Terminology: `S_read` is the oracle predicate over **all** `o1_read_return` stops of the Pass-2 run. It is true by default when there is none. `c_reads` (timeline) counts only reads that began inside [S' entry, t3], the window where the B1c claim is at risk. "Read-exercised" means `c_reads > 0`. The record keeps no per-point count of return stops, so the number of points with at least one return stop is not derivable from `points.jsonl` (`n_b1c_with_return_stop` is null in the breakdown file).
- The preregistered falsifier is an accepted read at `o1_read_return` with Inv_o violated at a valid B1c point. It was not met; the seeded-bug control (V8-lite) shows the oracle can raise it (4 of 14 valid seeded B1c points, all with `interleave_shift`).

## H3 denominators (post hoc restatement)

- 408 points executed in 12 builds, 396 valid, 12 oracle-invalid (excluded); 108 planned points were unreachable.
- Points per signature among the 396 valid points: `[[], "", "hang", true, null]` 272; `[["L_others"], "", "hang", false, null]` 4; `[[], "", "none", true, true]` 64; `[["L_others", "L_repl", "R"], "", "hang", false, false]` 8; `[["L_repl", "R"], "", "none", true, false]` 48.
- The 4 failing signatures cover 332 of 396 valid points; the non-failing `none` signature covers 64.
- Miss rates over 1000 resamples (in the table above): hand-placed 87.5%, random-10% 80.2%, random-25% 32.8%, random-50% 7.2%, full 0%.

## H4 baselines (post hoc, same 100 half splits, seed 8, 198 train / 198 test points per split)

| predictor | held-out accuracy | worst split |
|---|---|---|
| frozen state-class abstraction | 0.666 (Wilson [0.660, 0.673]) | 0.606 |
| majority signature of the training half | 0.686 | 0.621 |
| coarse static key (site class, kappa) | 0.686 | 0.611 |
| uniform chance over 5 signatures | 0.200 | |

The abstraction does **not** beat the majority-class or the coarse static predictor on pooled held-out accuracy. H4 stays a descriptive finding: it supports neither a claim that the abstraction predicts outcomes nor that static classes suffice. The 11 non-homogeneous classes (identical recorded state, different signature) show that the recorded state vector omits something that decides the outcome (Q, guard depth and stacklets are not recorded).

## Scope of V5 on f10m

V5 (`validation/test_V5_oracle.py`) is validated on the f10 builds. The f10m builds are gated by `validation/test_V1_f10m.py` (boot determinism, inventory, baseline bytes), the two-pass oracle gates V3' and P8a, `validation/test_V8_lite.py` (positive and negative controls on f10m) and `validation/test_E1_record.py` (the record is self-consistent, and every no-fault control had `S_read` true). V5 itself was not re-run on f10m.
