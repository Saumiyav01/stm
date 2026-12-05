# V8-lite: seeded bug 1 (proposal 8.1)

Bug 1: in `f10m-*-seeded1` the writer publishes `tail` before writing the slot, and the rollback guard is dropped after the `MutexGuard`, so `tail` is rolled back without the lock (FACT-V8SEED). Points: every execution by S of the P site of `make_rec`, inside that window; the unseeded `f10m-B1c` is injected at the P site of `push` at the same k. Each point is the five-run ADR-004 protocol of the dry run.

Pass rule (8.1): bug 1 flagged at >= 1 point by S_read, and no negative control flagged. Negative controls: the unseeded build at the same points, and every seeded point's stop-matched control (same stops, no fault).

| build | role | points | valid | S_read flagged | S_state false | control flagged | flagged k |
|---|---|---|---|---|---|---|---|
| f10m-B1c-seeded1 | positive | 18 | 14 | 4 | 12 | 0 | [17, 18, 19, 20] |
| f10m-B1r-seeded1 | reported | 18 | 16 | 0 | 0 | 0 | - |
| f10m-B1c | unseeded | 20 | 20 | 0 | 0 | 0 | - |

## Signatures

| role: signature | points |
|---|---|
| positive: `[["L_repl", "R", "S_iso", "S_read", "S_state"], "O1.copyout", "none", true, false]` | 2 |
| positive: `[["L_repl", "R", "S_iso", "S_read"], "O1.copyout", "none", true, false]` | 2 |
| positive: `[["L_repl", "R", "S_state"], "O1.slot.crc", "none", true, false]` | 8 |
| positive: `[["L_repl", "R", "S_state"], "O1.slot.seq", "none", true, false]` | 2 |
| positive: `invalid:determinism` | 2 |
| positive: `invalid:marker-order+determinism` | 2 |
| reported: `[[], "", "none", true, true]` | 16 |
| reported: `invalid:marker-order` | 2 |
| unseeded: `[["L_repl", "R"], "", "none", true, false]` | 20 |

Planned points that did not run (unreachable or harness error): 4
- unreachable B1c _ZN4f10m6seeded8make_rec17hf21c825ace3128afE+18: _ZN4f10m6seeded8make_rec17hf21c825ace3128afE+18: 26 of 27 hits
- unreachable B1c _ZN4f10m6seeded8make_rec17hf21c825ace3128afE+18: _ZN4f10m6seeded8make_rec17hf21c825ace3128afE+18: 26 of 28 hits
- unreachable B1r _ZN4f10m6seeded8make_rec17he8100f7576eeae2aE+18: _ZN4f10m6seeded8make_rec17he8100f7576eeae2aE+18: 26 of 27 hits
- unreachable B1r _ZN4f10m6seeded8make_rec17he8100f7576eeae2aE+18: _ZN4f10m6seeded8make_rec17he8100f7576eeae2aE+18: 26 of 28 hits

**Result: PASS**

B1r is reported, not part of the rule: under B1r the faulted S keeps priority 4 while it unwinds (FACT-UNWPRIO), so the consumer cannot run between the unlock and the rollback.
