# V7: equivalence-class abstraction measurements (proposal 3.3)

Dry run on `f10m`: 72 points run in 12 builds (24 planned points were not reached). Every point is five QEMU runs: Pass 1, Pass 2, a second Pass 2 and the stop-matched control with and without marker stops (`ppe.campaign.e1`). QEMU counts are icount only.

## Integrity (proposal 5.1)

| cell | points | oracle-invalid | rate | reasons |
|---|---|---|---|---|
| B0 | 6 | 0 | 0.0% | - |
| B0-deep | 6 | 0 | 0.0% | - |
| B0-hog | 6 | 0 | 0.0% | - |
| B0-hog-deep | 6 | 0 | 0.0% | - |
| B1c | 6 | 0 | 0.0% | - |
| B1c-deep | 6 | 0 | 0.0% | - |
| B1c-hog | 6 | 0 | 0.0% | - |
| B1c-hog-deep | 6 | 0 | 0.0% | - |
| B1r | 6 | 0 | 0.0% | - |
| B1r-deep | 6 | 0 | 0.0% | - |
| B1r-hog | 6 | 0 | 0.0% | - |
| B1r-hog-deep | 6 | 0 | 0.0% | - |

Invalid points in total: 0 of 72 (0.0%). Cells over the preregistered 5% budget: none. Invalid points are excluded from the partition and counted here; they are never scored.

## Static classes of sites

Key: (class, in-drop flag, cleanup drops of the containing function). `reachable` = sites whose decision instruction the golden run executes.

| build | sites | static classes | reduction |
|---|---|---|---|
| f10m-B0 | 49 | 20 | 59.2% |
| f10m-B0-deep | 55 | 20 | 63.6% |
| f10m-B0-hog | 52 | 20 | 61.5% |
| f10m-B0-hog-deep | 58 | 20 | 65.5% |
| f10m-B1c | 49 | 20 | 59.2% |
| f10m-B1c-deep | 55 | 20 | 63.6% |
| f10m-B1c-hog | 52 | 20 | 61.5% |
| f10m-B1c-hog-deep | 58 | 20 | 65.5% |
| f10m-B1r | 49 | 20 | 59.2% |
| f10m-B1r-deep | 55 | 20 | 63.6% |
| f10m-B1r-hog | 52 | 20 | 61.5% |
| f10m-B1r-hog-deep | 58 | 20 | 65.5% |

## Dynamic classes of points (valid points)

- points: 72
- final classes: 9
- compression ratio (classes / points): 0.125
- classes that stayed non-homogeneous (identical sigma, different signature): 3
- signatures in the dry run: 3; found by one representative per class: 1
- state-vector fields NOT in the key because the harness has no verified location for them: Q (runnable tasks at or above the victim's priority, SysTick pending), live-guard depth, stacklet count

Fields that forced splits, ranked (a field that forces many splits is a missing dimension of the coarse key):

- none: every coarse class was already signature-homogeneous

Fields offered to refinement, in tie-break order: victim_prio, victim_state, victim_inherited, nested_drop_cnt, unwind_pending, victim_unwinding, o1_owner, ring_count, head_slot, tail_slot.

## Held-out prediction (100 random half splits)

- held-out points over all splits: 3600; matched by a class: 3552 (98.7%); unpredicted: 48
- accuracy on matched points: 0.749, Wilson 95% [0.734, 0.763]; worst single split 0.639
- the 100 splits reuse the same points, so the pooled interval is optimistic; the worst split is the honest floor

Preregistered reading (3.3, wording only, not a gate): 'interesting' if the lower Wilson bound is at least 80% and classes are at most 20% of points. Here: **descriptive finding**.

## Failure signatures

| signature | points | sites |
|---|---|---|
| `[[], "", "hang", true, null]` | 56 | 35 |
| `[[], "", "none", true, true]` | 10 | 7 |
| `[["L_repl", "R"], "", "none", true, false]` | 6 | 6 |

## Injection-rule coverage

72 of 72 points use a rule that gate V2' validated (P and Pd on `svc` prologues, X and E on `call` sites); the rest are tail calls and predicated calls, whose rule (a tail call keeps the caller's LR) was not validated.

## Schedule check (proposal 4.2, Pass-2 timeline, B1c points whose victim is S)

- B1c points with victim S: 8
- S' entry before t3 (overlap occurs): 6
- of those, a consumer read began between S' entry and t3: 4
- paired points, hog on vs off: 1; with t3 - t1 longer under the hog: 0
