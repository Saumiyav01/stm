# ADR-006: marker order is checked per task; cross-task interleaving is measured

Status: accepted (user choice "Option 1: per-task marker order", 2026-12-04)

## Context
- Integrity rule (b) of ADR-004 / proposal 5.1 required the global marker sequence of Pass 2 to
  equal that of Pass 1. The sequence merges the markers of task S (`s_entry`, `s_ckpt`) and of
  task C (`o1_read_entry`, `o1_read_return`, `o1_ckpt`).
- FACT-TICKSTOP: every gdb stop and resume advances Hopter's `TICKS` by 1. Pass 2 stops at C's
  markers, so the tick-based sleeps in Pass 2 expire early. The task woken next can then differ
  from Pass 1 by one tick.
- Measured: after ADR-005 the `--limit 8` dry run had 40 of 72 points oracle-invalid, all with
  `marker-order` alone (no marker-count, determinism or non-repeatable). Every B1r/B1c point
  with victim S was among them. Two of them were re-run alone (`scratch/order_probe.py`;
  `scratch/op_B1c_pd.log`, `scratch/op_B0_fmt.log`). In both, Pass 2 ran S's `s_ckpt` before
  C's `o1_ckpt` or t3, where Pass 1 ran it after: the same tasks run the same markers, but the
  interleaving moves by one tick. The two Pass-2 runs were identical, so this is a fixed effect
  of the stops, not noise.
- Proposal 5.1 rule (b) is there to pair the k-th marker hit of Pass 2 with the k-th hit in
  Pass 1. Pairing is per marker and therefore per task (FACT-MKTASK: each marker belongs to one
  task). Cross-task order is not needed for pairing.

## Decision
- Rule (b) compares, for each task, the ordered list of marker names executed by that task in
  Pass 1 and in Pass 2 (`two_pass.invalid_reasons(..., task_of)`). The task of each marker is
  fixed by FACT-MKTASK (`e1.MARKER_TASK`). t3 (the victim's `svc 253`) is its own group (Amendment 1).
  A marker without a task raises an error.
- A different cross-task interleaving is not an invalid run. Every point records it in
  `PointResult.interleave_shift` (`two_pass.interleaving_shift`). The dry-run notes and the E1
  report give its rate per cell.
- Unchanged: marker-count (a), the non-repeatable check (c), which still compares the full
  global sequences of the two Pass-2 runs, the determinism check (d) and the bit-band rule (e).
  No QEMU flag, predicate or injection rule changes. Without `task_of` the function keeps the
  old global rule (validation/test_P8a_two_pass_oracle.py still holds).

## Amendment 1 (2026-12-05): t3 is its own group
- The first version put t3 in the victim's group. The `--limit 8` dry run under that rule had
  4 of 72 points oracle-invalid. All 4 were the same point: the MutexGuard-drop Pd site, victim
  S, k = 2, in the four B1c builds. In `scratch/op_B1c_pd.log` the replacement S' (started by
  concurrent restart while the old S unwinds, FACT-UNWPRIO) runs `s_ckpt` before the old S's t3
  in Pass 2 and after it in Pass 1. That is two task instances interleaving, the effect this ADR
  measures instead of checking.
- After the injection the unwinding victim executes no marker except t3: every marker call is in
  body code, none in a `Drop` impl or landing pad (FACT-MKTASK). t3 is therefore its own group
  ("unwind") and is not ordered against S, S' or C. Its count is still checked by rule (a).

## Why S_iso and L_others stay exact
- Both compare the injected run with the stop-matched control (proposal 5.1, 8): c2 stops at the
  same `dec` hit and the same Pass-2 markers as p2, without the diversion. The stops shift ticks
  the same way in both runs, so the comparison is between runs with the same stop schedule.
- The determinism check (d) still requires every marker-free predicate (S_state, S_iso,
  L_others, L_repl, R, T) to be equal in p1 against c1 and p2 against c2. An interleaving shift
  that changes any outcome therefore still makes the point invalid.

## Consequences
- S_read is judged on the Pass-2 reads (5.3). Where `interleave_shift` is true, C's reads in
  Pass 2 may interleave with S's updates differently from Pass 1. Points with an exposed read and
  `interleave_shift` true are listed separately in the E1 report, so the reader can see whether
  an H1 event arises only under the shifted interleaving.
- The rate of `interleave_shift` is a measured property of the Pass-2 stop protocol, reported
  next to the invalid rate. It is not a timing claim.
