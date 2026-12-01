# P5 — what the oracle can and cannot decide

Evidence per run: (a) memtrace log = events with insn count, pc, data address and size, **no stored values and no current-task identity** (QEMU 6.2 plugin API, FACT-QEMU); only SRAM/CCMRAM accesses are logged (FACT-MEM); (b) final RAM read by the injector: `SHARED.owner` pointer, at the exit breakpoint (FACT-EXIT) or, after a hang, at the horizon; (c) the RunRecord (terminal, t0, config, site); (d) ELF symbols. Heartbeat counters (PPE_DONE) and target logs are not read.

| Outcome field | status | derivation |
|---|---|---|
| s_state | derived | `SHARED.owner` == 0 in the final RAM (no leaked mutex; FACT-OFF) AND no logged data access outside SRAM/CCMRAM (FACT-MEM). Task-state transitions are NOT checked: values are not in the trace. |
| s_read | None | needs values of invariant objects over time |
| s_isolation | None | F10 emits no frames to compare with golden |
| l_others | derived | no gap in SHARED.owner-store activity (each acquire/release stores the pointer, FACT-OFF) longer than `BLOCKED_FACTOR` (2) x the golden run's longest gap, over [t0, run end] including the tail |
| max_blocked_icount | derived | the longest such gap, in plugin instruction counts |
| l_replacement | derived (None for B0) | SVC 253 (landing) seen AND the trigger pc executed at least as often as in golden (the injected hit never runs, so a restarted body must supply it) |
| recovered | derived (None for B0) | terminal `none` AND s_state AND l_others AND l_replacement AND at least as many owner stores as golden. This is "workload completed", not the blueprint's K=10 matching periods |
| t0..t3 | derived | t0 = golden n; t1 = start_unwind_entry; t2 = SVC 252; t3 = SVC 253 (unwind done). The t1/t2 definitions are this oracle's. |
| t4, d_out, missed_deadlines, detected | None | need correct C frames / DETECT frames |
| label | derived | `derive_label(terminal, s_state, recovered)`; "recovered, exposure unknown" because s_read is unavailable |

The requested names `s_mutex`, `s_mem`, `r_converged`, `r_clean` are not schema fields: s_mutex and s_mem are folded into s_state, r_converged is `recovered`, r_clean is not derivable (needs s_read).

## Bound (measured)
Golden owner-store gaps: max 9,989,930 (B0 and B1r builds identical in this respect), 123 stores. Injected B1r k=1: 8,991,441 (post-t0); k=3: 9,997,803; so a factor 1 would misflag k=3 (+7,873). B0 hang k=1: tail 100,994,682; k=3: 83,998,509. Factor 2 separates them; it is a design tolerance, not a FACT.

## Known weaknesses
- The out-of-bounds check cannot fire on real traces: the plugin logs only in-range accesses. It validates the trace, and catches out-of-range records if the plugin ever logs them. Real out-of-bounds writes (e.g. a stack overflow into a neighbour) are NOT detected.
- At a hang the owner is read at an arbitrary instant; a transient legitimate hold would read as a leak. Not seen on B0 (owner 0).
- l_replacement does not show the replacement made progress, only that its body was entered after landing.
- B0 hang is detected through l_others (main never takes its final lock) and terminal `hang`; tasks cannot be attributed individually.
