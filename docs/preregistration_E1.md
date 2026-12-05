# Preregistration: E1 record campaign (proposal rev 8, phase P8d)

Frozen by the annotated tag `prereg-E1-v1`. The E1 driver (`python -m ppe.campaign.e1run`)
refuses to run when the tree has uncommitted changes to tracked files, when the tag is missing,
or when any frozen path differs from the tag: this document, `firmware/`, `plugins/`, and
`host/ppe/{campaign,oracle,qemu,inject,scanner,abstraction,analysis,schemas}`.
The analysis is `python -m ppe.analysis.report` over the stored dataset; no test below reads
anything else.

## 1. Frozen artifacts

**Builds.** The twelve `f10m` ELFs (proposal 4.3): B0, B1r and B1c, each with hog off or on and
depth shallow or deep (`make f10m-elfs`). Each ELF's sha256 is in
`build/thumbv7em-none-eabihf/f10m-*/f10m.elf` and is copied into `results/E1/manifest.json` by
the driver. At the freeze:

| build | sha256 |
|---|---|
| f10m-B0 | df6324dd485b6f8d66e5913d7c636f8e8c315f19827da86ca314a1eeb0fa2766 |
| f10m-B0-deep | d1b3b81c3fa5bf881a6452d808026f5e787af4ca2e667eaf9996b8558ca656db |
| f10m-B0-hog | 3221dc21e99717744a81937738f194b0449fe163868863dfc3f422665ab106fe |
| f10m-B0-hog-deep | 9bdd46950b21002f608d1dc3e2e6db1d18abf467750336c2e03d38ec21a2c94d |
| f10m-B1r | daf7059d8ad1d6eee9510f60834df4adad00cfcc42b8db2adf77aac8d25f95f5 |
| f10m-B1r-deep | 065e0e90f1dbe1ff31f72a0d55deb68dad49f03e1b74023aca298aae1462f817 |
| f10m-B1r-hog | a947a1a4bbf993000e5031650a6d90281b510b47df6bec80a8e1c6fcf8bc23e1 |
| f10m-B1r-hog-deep | 69009818e97974542a6c3ff8ddbd4b80626d87daba786279ee74d6ccb5a3dffb |
| f10m-B1c | a6ae66c99c1eca0773917b4c9bf41aa2333c207a341849be0958c12e85639965 |
| f10m-B1c-deep | 74676e2e3adc88fee08eb3c624c3c2c438df816842b7476bb67face9357b7e30 |
| f10m-B1c-hog | 9bb1fd88f2b61e748ec11989e7cf8b1d6185fb8ae16eb8e1c4e5ebf7ab4ca2b7 |
| f10m-B1c-hog-deep | f6eac71352302dcaf7391e99263958f25b3ef0578e42bfc2b02e76f90c079fce |

**Inventory.** The Rev 8 scanner (`ppe.scanner.inventory`, classes P, Pd, E, X with their
decision instruction `dec`) over each ELF. A point is (site, k, victim task). The census uses
the unstopped golden trace (`ppe.campaign.e1.plan_points`). For each `dec`, the point is the
first execution by each victim task: S (priority 4) or C (priority 5). Handler-mode functions
are excluded by name. The run then checks the task and the mode at the stop (FACT-XPSR); a
mismatch makes the point unreachable and is counted, never scored. At the freeze the plan has
40 points per shallow build and 46 per deep build (P 34/40, Pd 3, E 3), 516 in total.

**Injection.** The per-class rules of proposal 6.2 (`ppe.campaign.point.divert`):
- P: PC := `start_unwind_entry`.
- Pd: TLS+8 := 1 (FACT-TLS).
- X: LR := call return, PC := `start_unwind_entry`.
- E: PC := the sink block.

`v2p_covered` marks the points whose rule gate V2' validated.

## 2. Protocol per point (ADR-004 and proposal 5.1, 8)

There are five QEMU runs per point, all under `host/ppe/qemu/launch.py` with the ADR-003 icount
flags:
1. Pass 1, injected, no marker stops.
2. Pass 2, injected, stops at every marker plus t3.
3. Pass 2 repeated.
4. The stop-matched control without marker stops.
5. The stop-matched control with the Pass-2 marker stops.

Both controls stop at the same `dec` hit k and follow the same hop and marker schedule as the
injected runs, with no diversion.

**Horizon (ADR-005).** A run that has not exited ends at a guest-time horizon of 2x the build's
golden-run instruction count (`dryrun.HANG_FACTOR`), read from the trace without stopping the
guest; T = hang means "not exited by then". Wall time is only a 600 s crash guard
(`dryrun.HORIZON_S`): a run that reaches it is a harness error listed in `meta.json`, never a
verdict.

**Integrity (invalid run).** Any of the following makes a point oracle-invalid:
- marker-count
- marker-order, per task (ADR-006): for each task (FACT-MKTASK; t3, the victim's unwind, is its own group) the
  ordered marker names of Pass 2 must equal those of Pass 1. A different cross-task
  interleaving is recorded per point as `interleave_shift`, reported per cell, and is not a
  validity rule.
- non-repeatable (the two Pass 2 runs differ in the global marker sequence)
- bitband-access
- determinism: a marker-free predicate differs between Pass 1 and Pass 2

An invalid point carries no verdict and is excluded from every test. The invalid count is
reported per cell against the 5% budget, which is not asserted.

**Predicates (proposal 2.2, `ppe.campaign.e1.preds`, `run_plan`).**
- S_state: the O1 owner is free at the horizon, the ring invariants hold at the horizon, and they hold at the first checkpoint after t3.
- S_read: no accepted read at `o1_read_return` violates Inv_o. The read is judged on the copy-out buffer and the counters read at that marker (5.3): count <= 16, and seq consecutive with the previous accepted read.
- S_iso: consumer frames match the stop-matched control.
- L_others: the victim's progress markers are not fewer than in the control, and the largest gap is at most 2x the control's.
- L_repl and R, for S under B1r/B1c only: L_repl means the replacement re-enters after t3. R means T = none, S_state and S_read hold, and the last 10 frames equal the control's.
- T: one of none, T0a (the unwinder never entered), hang.

D_out and M_dl are not evaluated.

**Signature (2.3).** sig = (sorted violated predicates, first violating object.field, T,
L_others, L_repl). A failing point is a valid point with a violated predicate, or with T = hang
or T = reset.

## 3. Hypotheses and tests

Confirmatory family: H1 and H3, Holm-Bonferroni at alpha = 0.05 (`ppe.analysis.stats.holm`).
H2 is not measured (below). H4 and everything else are exploratory.

**H1 (confirmatory).** The event is an exposed accepted O1 read (S_read = false) at a valid B1c
point.
- Falsifier: any such point. Exposed B1c reads at points with `interleave_shift` are counted
  separately as well (ADR-006); they still count toward the falsifier.
- With zero events in N valid B1c points, the report gives the one-sided exact 95% upper bound 1 - 0.05^(1/N).
- Paired test: B1c against B1r, with points paired on (function with its hash suffix removed, offset, victim, hog, depth). The test is the exact two-sided sign test on the pairs exposed in one config only, and its p enters Holm.
- Positive control: V8-lite (seeded bug 1, `pilot/V8_lite.md`).

**H2: not measured in E1.** Separating H_res from I_sched needs the victim's running intervals
and the time of its unlock. The record has neither. Context switches are logged without the
incoming task, because the 6.2 plugin API cannot read guest memory. H2 is therefore reported as
not measured, and no bound is frozen. This is a deviation from 2.4, which expected the dry run to
measure the bound.

**H3 (confirmatory only if its precondition holds).** 1000 resamples, seed 2024, over the valid
E1 points.

Strategies:
- hand-placed: per cell and victim task, one site chosen uniformly; all of its points.
- random 10%, 25%, 50%: per cell, ceil(f · n) points without replacement.
- full: all points.

Precondition (2.4): the number m of failing signatures is at least 3, and at least one signature
occurs at 10 or fewer points. Otherwise H3 is exploratory and leaves the Holm family.

Test:
- (a) hand-placed misses at least one full-enumeration signature in every resample;
- (b) the random-25% miss rate is at least 5%, decided by the lower Wilson 95% bound >= 0.05.

The p entering Holm is the one-sided exact binomial P(X >= observed | n = 1000, p = 0.05). Also
reported: signatures with their point and site counts, detection rate per strategy with Wilson
95%, and the expected points to first find each signature, (N + 1) / (c + 1).

**H4 (measurement).** The state-class abstraction of 3.3 (`ppe.abstraction.partition`):
- Coarse key C0 = (class, kappa, O1 owner, phase, ring-count class).
- Refinement by information gain over the fields victim_prio, victim_state, victim_inherited, nested_drop_cnt, unwind_pending, victim_unwinding, o1_owner, ring_count, head_slot and tail_slot (tie-break in this order).
- Held-out prediction over 100 random half splits, seed 8, Wilson 95%.

Reported: compression ratio, class sizes, split-field ranking, held-out accuracy and the worst
split. The reading "interesting" (lower bound >= 80% and classes <= 20% of points) is wording
only.

## 4. Gates before E1 (proposal 9) and deviations

| gate | status at the freeze |
|---|---|
| V1 on f10m | passed (`validation/test_V1_f10m.py`) |
| V5 rerun on f10m | **not run**; the schedule check of 4.2 is reported in `pilot/V7_abstraction.md` instead |
| V7 | passed (`validation/test_V7_abstraction.py`, `pilot/V7_abstraction.md`, dataset `pilot/V7_dryrun/`) |
| V8-lite | **PASS** (`validation/test_V8_lite.py`, `pilot/V8_lite.md`): bug 1 flagged by S_read at 4 of 14 valid B1c points (k = 17-20), the unseeded build at 0 of 20, every no-fault control at 0. All 4 flagged points have `interleave_shift` = true (ADR-006). |

**Known limits:**
- E-class injection does not force the sink operands.
- kappa is the whole function's cleanup, not the pc-specific one.
- Q, the guard depth and the stacklet count are not in the state vector.
- Tail-call and predicated X/E rules are not V2'-validated (`v2p_covered` = false).
- Harness errors (for example a marker hop that does not complete) are listed in `meta.json`, not scored.
- The Pass-2 stops change the cross-task interleaving at many points (ADR-006, FACT-TICKSTOP):
  in the dry run at 16 of 24 B1r points, 16 of 24 B1c points and 8 of 24 B0 points. Such a
  point is valid when every task's own marker order and every marker-free predicate match;
  S_read at it is judged on the shifted interleaving and is reported separately.
- The laptop host can suspend; runs are wrapped in `systemd-inhibit`. QEMU guest time and the
  monotonic crash guard do not advance during a suspend.

## 5. Dry-run observations used for the plan

Dry run: `python -m ppe.campaign.dryrun --limit 8` at commit 39fa629 (tool version in every row), 8 points per
build, data in `pilot/V7_dryrun/`, report `pilot/V7_abstraction.md`. It went through three rounds,
all reported here:

1. Wall-clock horizon 45 s, 8 workers: 61 of 72 points oracle-invalid (marker-count 45,
   determinism 40, marker-order 14, non-repeatable 5). Cause: hung runs were cut at different
   guest points under load. Fix: ADR-005 guest-time horizon.
2. Guest-time horizon, global marker order: 40 of 72 invalid, all `marker-order`, all B1r/B1c
   points with victim S among them. Cause: Pass-2 stops shift the tick (FACT-TICKSTOP) and with
   it the interleaving of S and C (`scratch/op_B0_fmt.log`, `scratch/op_B1c_pd.log`). Fix:
   ADR-006 per-task order. A first version put t3 in the victim's group and left 4 of 72
   invalid (the B1c MutexGuard-drop point, where S' runs during the old S's unwind); ADR-006
   Amendment 1 makes t3 its own group. The same round had 12 harness errors
   (`MarkerHopFailed`); the cause was a context switch inside a marker hop, fixed by letting
   the hop complete at its own stop (`Pass2Observer.handle`).
3. Final, all fixes: 96 planned, 72 run, 24 unreachable (the stop was in main or in handler
   mode, or the k-th hit was not reached under stops), 0 harness errors, **0 of 72
   oracle-invalid** (0% in every cell). Valid signatures: `[[], "", hang, true, null]` 56
   points, `[[], "", none, true, true]` 10 (not failing), `[["L_repl","R"], "", none, true,
   false]` 6 (B1c, victim S). Failing signatures m = 2, so on the dry run H3's precondition is
   not met; it is evaluated on the E1 data as stated in 3. T = hang at 56 of 72 points: every
   point whose victim is C, and S under B0, never exits (the victim is not restarted).
   `interleave_shift`: B0 8/24, B1r 16/24, B1c 16/24.
4. H4 on the dry run: 9 classes over 72 points (ratio 0.125), held-out accuracy 0.749, Wilson
   95% [0.734, 0.763], worst split 0.639: "descriptive finding".
5. Schedule check (4.2): 8 B1c points with victim S; S' entered before t3 at 6; at 4 of those a
   consumer read began between S' entry and t3.

Cost: one point is five QEMU runs; a hung run lasts 2x the golden run's guest time. The final
dry run took 109 min for 72 points with 8 workers; E1 (516 planned points) is expected to take
about 13 h.
