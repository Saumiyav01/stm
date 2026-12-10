# E1 protocol addendum (post hoc)

`docs/preregistration_E1.md` is frozen at tag `prereg-E1-v1` and is not edited. This addendum restates what E1 tests and traces each gate to its artifact. It adds no hypothesis and changes no frozen number. Results: `results/E1_report.md`.

## 1. What E1 tests

**Setting.** 12 f10m builds (policies B0, B1r, B1c; hog and depth variants); 516 planned (build, site, k) points, 408 run, 108 unreachable, 12 oracle-invalid, 396 valid.

| hypothesis | operational null / event | falsifier | inferential status | outcome |
|---|---|---|---|---|
| **H1** | Under B1c, no consumer read is accepted with the invariant violated | an accepted read at `o1_read_return` with Inv_o violated (`S_read = false`) at a valid B1c point | **bounded non-falsification**; the preregistered test is confirmatory, but the data exercise it at only 24 of 132 points | 0 exposed; 95% upper bound 0.1173 over the 24 read-exercised points, 0.0224 unconditional |
| **H2** | inheritance under demotion | n/a | **unmeasurable**: the record has no per-task running intervals or unlock time | not measured |
| **H3** | enumeration finds no more failure signatures than sampling | the preregistered prediction needs both (a) hand-placed misses at least one full-enumeration signature in **every** resample and (b) random-25% miss rate with lower Wilson bound >= 0.05 (1000 resamples, seed 2024) | **confirmatory** (precondition met: m = 4 failing signatures, one at 4 points) | **prediction not supported**: (b) holds (miss rate 32.8%, Wilson [0.300, 0.358]; this is the p that entered Holm, adjusted p = 0) but (a) fails (hand-placed misses in 87.5% of resamples, not 100%). Signatures: 272, 48, 8 and 4 valid points |
| **H4** | equivalence classes of the state vector do not predict failure signatures | held-out accuracy of the class partition (100 half splits, seed 8) | **exploratory measurement** (reading wording only) | 0.666, below the majority baseline 0.686 (`results/E1_h4_baselines.json`) |

Notes: `S_read` is judged over all return stops of the Pass-2 run and is true by default when there is none. The read-exercised subset (`timeline.c_reads > 0`) is a post hoc stratum, so its bound is exploratory. Pass-2 stops shift the cross-task interleaving (`FACT-TICKSTOP`, `adr/ADR-006`); the shift is recorded per point and counted per cell in `results/E1_report.md`.

## 2. Protocol-to-artifact traceability

Status is the result recorded in the committed artifact or the gate run of this session (2026-12-10); a gate marked *not re-run* has a committed report from the date in its commit history.

| gate | test | artifact | status | deviation from the preregistration |
|---|---|---|---|---|
| R scanner recall | `validation/test_R_scanner.py` | `pilot/R_scanner_benchmark.md` | PASS (recall and precision 1.000, 16 of 16 rows); *not re-run* | scoped to `firmware/bench/` and this toolchain, not to f10m |
| V1 boot determinism | `validation/test_V1_boot.py` (f10), `validation/test_V1_f10m.py` (f10m) | `pilot/f10_baseline.sha256` | PASS, 30 and 26 tests, re-run today | none; f10 baseline ELFs byte-identical |
| V2' injection equivalence | `validation/test_V2p_equivalence.py` | `pilot/V2p_equivalence.md` | PASS (0 failures in 168 pairs); *not re-run* | run on the `equiv` firmware, not on f10m |
| V3' calibration | `validation/test_V3p_calibration.py` | `pilot/V3p_calibration.md`, `pilot/V3p_golden_run_inference.md` | PASS (15 of 15); *not re-run* | 5 of 1,000 golden runs per config executed, 995 inferred from ADR-003 determinism; calibration on the B1r matrix |
| V4 injection harness | `validation/test_V4_inject.py` | none (assertions only) | PASS, re-run today | f10 builds; E1 uses the two-pass harness (ADR-004) |
| V5 oracle | `validation/test_V5_oracle.py` | none (assertions only) | PASS on f10, re-run today | **not run on f10m** (prereg section 4). f10m is covered by V1_f10m, V3', V8-lite and `test_E1_record.py` |
| V7 abstraction dry run | `validation/test_V7_abstraction.py` | `pilot/V7_abstraction.md`, `pilot/V7_dryrun/` | PASS (0 of 72 invalid, `--limit 8`) | a dry run, not the record |
| V8-lite seeded bug 1 | `validation/test_V8_lite.py` | `pilot/V8_lite.md`, `pilot/V8_lite/` | PASS (4 of 14 valid seeded B1c points flagged; unseeded 0 of 20; controls 0) | all 4 flagged points have `interleave_shift` |
| V9 campaign mechanics | `validation/test_V9_campaign.py` | none (assertions only) | PASS, re-run today | exercises `ppe.campaign.run`, not the E1 runner (`ppe.campaign.e1run`); E1 integrity is checked by `test_E1_record.py` and the manifest |

Other deviations, all in `docs/preregistration_E1.md`: the guest-time horizon of 2x the golden instruction count (`adr/ADR-005`), per-task marker order (`adr/ADR-006`), no V5 on f10m, H2 unmeasurable.

## 3. Post hoc artifacts (not frozen)

`results/E1_read_exposure_breakdown.json` and `scripts/e1_read_exposure.py` (read-exercised contingency); `results/E1_h4_baselines.json` and `scripts/e1_h4_baselines.py` (majority and coarse-static baselines); `scripts/e1_regen_report.py` (appends the post hoc sections to `E1_report.md` and `E1_stats.json`; the frozen generator output is otherwise unchanged); `validation/test_E1_record.py`.
