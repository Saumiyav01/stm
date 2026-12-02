# V2' injection equivalence (proposal 6.1-6.3)

ELF: `build/thumbv7em-none-eabihf/equiv/equiv.elf` (firmware/src/equiv.rs, config B0, one site per run, QEMU icount only).
Per site: a natural run (the trigger fires by itself) and an injected run (trigger disarmed, same first-stacklet size, panic forced at `dec(s)` of the Rev 8 inventory), compared at the unwind boundary (P, Pd) or the first landing pad (X, E).

## Pair counts and bounds

| class | required | sites run | natural trigger reached | pairs passing | failures | 95% upper bound on failure rate |
|---|---|---|---|---|---|---|
| P | 30 | 32 | 32 | 32 | 0 | 8.9% |
| Pd | 50 | 52 | 52 | 52 | 0 | 5.6% |
| X | 30 | 32 | 32 | 32 | 0 | 8.9% |
| E | 50 | 52 | 52 | 52 | 0 | 5.6% |

Bounds are per class and never pooled (proposal 6.3). A bound applies only to the stratum of sites built here (distinct sites of one generated firmware), not to Hopter at large.

## Field-by-field match rates

### P

| field | equal | compared | allowed differences |
|---|---|---|---|
| 1 r4-r11, d8-d15 | 32 | 32 | 0 |
| 2 SP, LR as captured | 32 | 32 | 0 |
| 6 full UnwindInitContext | 32 | 32 | 0 |
| 3 Task state, priority, is_unwinding (boundary) | 32 | 32 | 0 |
| 4 TLS words +0/+4/+8 (boundary) | 32 | 32 | 0 |
| 5 mutex owner is the current task (boundary) | 32 | 32 | 0 |
| 7 landing-pad sequence (svc 253 pcs, in order) | 32 | 32 | 0 |
| 8 outcome proxy (return code, lock free at exit, svc 253 count) | 32 | 32 | 0 |
| allowed: STACK_EXTEND_COUNT natural = injected + 1 | 32 | 32 | 0 |

### Pd

| field | equal | compared | allowed differences |
|---|---|---|---|
| 1 r4-r11, d8-d15 | 52 | 52 | 0 |
| 2 SP, LR as captured | 52 | 52 | 0 |
| 6 full UnwindInitContext | 52 | 52 | 0 |
| 3 Task state, priority, is_unwinding (boundary) | 52 | 52 | 0 |
| 4 TLS words +0/+4/+8 (boundary) | 52 | 52 | 0 |
| 5 mutex owner is the current task (boundary) | 52 | 52 | 0 |
| 7 landing-pad sequence (svc 253 pcs, in order) | 52 | 52 | 0 |
| 8 outcome proxy (return code, lock free at exit, svc 253 count) | 52 | 52 | 0 |

### X

| field | equal | compared | allowed differences |
|---|---|---|---|
| 1 r4-r11 (first landing pad) | 32 | 32 | 0 |
| 2 SP, LR (first landing pad) | 32 | 32 | 0 |
| 6 UnwindInitContext (entry; absent runtime frames) | 0 | 32 | 32 |
| 3 Task state, priority, is_unwinding (first landing pad) | 32 | 32 | 0 |
| 4 TLS words +0/+4/+8 (first landing pad) | 32 | 32 | 0 |
| 5 mutex owner is the current task (first landing pad) | 32 | 32 | 0 |
| 7 landing-pad sequence (svc 253 pcs, in order) | 32 | 32 | 0 |
| 8 outcome proxy (return code, lock free at exit, svc 253 count) | 32 | 32 | 0 |

### E

| field | equal | compared | allowed differences |
|---|---|---|---|
| 1 r4-r11 (first landing pad) | 52 | 52 | 0 |
| 2 SP, LR (first landing pad) | 52 | 52 | 0 |
| 6 UnwindInitContext (entry; absent runtime frames) | 52 | 52 | 0 |
| 3 Task state, priority, is_unwinding (first landing pad) | 52 | 52 | 0 |
| 4 TLS words +0/+4/+8 (first landing pad) | 52 | 52 | 0 |
| 5 mutex owner is the current task (first landing pad) | 52 | 52 | 0 |
| 7 landing-pad sequence (svc 253 pcs, in order) | 52 | 52 | 0 |
| 8 outcome proxy (return code, lock free at exit, svc 253 count) | 52 | 52 | 0 |

## Divergences

None: every pair passed.

Allowed differences observed (proposal 6.2):

- X: 6 UnwindInitContext (entry; absent runtime frames) | frames of the panic runtime are absent on the injected path; the boundary moves to the first landing pad (6.2) (32 pairs)
