# ADR-003: launch.py always passes `-icount shift=0,align=off,sleep=off`

Status: accepted (pending user review)

## Context
- Blueprint §1.2 (docs/blueprint.md:461) specifies `-icount shift=0,align=off,sleep=off` in the canonical QEMU line; `host/ppe/qemu/launch.py` shipped in P1 without it (ADR-001 changed only the machine).
- Without `-icount`, SysTick follows the host clock, so preemption points differ run to run. Measured with the memtrace plugin on B0, no `-icount`, two runs: traces differ (3257054 vs 3250502 bytes, first difference at byte 115649). With the flags, B0 and B1r each gave three byte-identical traces (pilot/P03_memtrace.md).

## Decision
`build_cmdline` always passes `-icount shift=0,align=off,sleep=off`. No other `-icount` variant is allowed without a new ADR. `-rtc clock=vm` from the blueprint line is not added: nothing in P3 depends on it.

## Consequences
- Virtual time is a pure function of instructions retired; QEMU times are icount only (no timing claims, CLAUDE.md).
- V1 (boot + baseline) must still pass with the flags; re-run as part of P3.
