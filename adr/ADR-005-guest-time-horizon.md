# ADR-005: guest-time horizon for runs that do not exit

Status: accepted (user choice "Guest-time horizon", 2026-12-04)

## Context
- ADR-004 ends a run at the exit `bkpt` (FACT-EXIT) or at a timeout. In the campaign the timeout
  was wall-clock time (`dryrun.HORIZON_S`).
- A run whose victim never recovers (C is not restartable; under B0, S is not either) never
  exits, so it always ends at the timeout. Wall time does not map to guest instructions when
  eight runs share the host. As a result Pass 1, Pass 2 and the second Pass 2 of one point were
  cut at different guest points.
- Measured: the `--limit 8` dry run with a 45 s guard and 8 workers had 61 of 72 points
  oracle-invalid (marker-count 45, determinism 40, marker-order 14, non-repeatable 5), with
  56 of 72 ending in T = hang. The same hanging point run alone was valid at both 45 s and 90 s
  (`scratch/horizon_probe.py`).
- A gdb breakpoint used as a guest clock (for example main's wait loop) is not an option. It
  would stop the guest every 5 ms of guest time, and every stop advances the kernel tick
  (FACT-TICKSTOP). Pass 1 must run without stops (ADR-004).
- The 6.2 plugin API cannot pause the guest. It can only log.

## Decision
- A run that has not exited is ended at a **guest-time horizon** of H instructions:
  `H = HANG_FACTOR x` the instruction count of the build's golden run (the last record of its
  trace). HANG_FACTOR is 2. The golden run of every f10m build is about 105 M instructions,
  which is about 105 ms of guest time at icount shift 0.
- The harness does not stop the guest to measure H. While it waits for the next stop it polls
  the plugin's trace file once per wall second (`memtrace.last_insn`). When the last record
  shows at least H instructions, it interrupts, reads the horizon ring and the O1 owner (as
  ADR-004 does at its timeout), and quits.
- The plugin buffers its output, so the actual end lies at or after H. Every task of f10m has
  finished or died well before H, so the state read there does not depend on how far past H the
  run went. When that is not the case, the ADR-004 integrity rules see it (marker-count,
  determinism) and the point is oracle-invalid. It is never scored.
- Wall time remains only a crash guard (`HORIZON_S = 600`). A run that reaches it before H
  raises `WallGuard`, which is a harness error listed in `meta.json` and never a verdict.
- No QEMU flag, predicate, integrity rule or injection rule changes.

## Consequences
- A hung run costs about 2 x the golden run's guest time. Alone that is about 50-75 s of wall
  time, longer under load.
- T = hang now means "not exited by 2x the golden run's guest time".
