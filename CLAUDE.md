# PPE — Panic-Point Enumeration for Hopter (thesis codebase)

Blueprint: docs/blueprint.md. Proposal rev 5 (docs/proposal.pdf) is for research design only.

## Ground truth, in order of authority
1. Source of third_party/hopter at the pinned commit (FACT-000).
2. docs/facts.md entries with status `verified`.
3. The proposal.
Your training data is NOT a source for Hopter, QEMU plugin APIs,
probe-rs flags, or STM32F412 register addresses.

## Hard rules
- FACT ledger: every Hopter/QEMU/board claim that code depends on must
  exist in docs/facts.md with a source location. Code cites it with
  `// FACT-xxx` (Rust/C) or `# FACT-xxx` (Python/other) on the line.
- Never call, name, or assume a Hopter API, struct field, symbol, or
  behaviour that is not in a `verified` FACT. If you need one: stop,
  grep third_party/hopter, quote lines with file:line, and propose a new
  FACT entry. Do not write code against it in the same step.
- Unverified until proven: priority inheritance, panicking(), Mutex
  poisoning, opt-out of concurrent restart, one-restart bound, RCB panic
  loop, "when possible" conditions (proposal §5).
- Code depending on an unverified FACT must fail loudly: Rust
  `compile_error!("needs FACT-xxx")`, Python `raise NeedsFact("FACT-xxx")`.
  Never stub with a guessed value.
- QEMU: the ONLY launch command is host/ppe/qemu/launch.py. Never change
  -icount flags without an ADR in adr/.
- No timing claims from QEMU; times there are icount only.
- The oracle never reads heartbeat counters or target logs as evidence.
  classify() inputs: RAM snapshots, memtrace log, UART/GPIO stream,
  icount/cycles.
- Do not edit validation/ expected values to make a test pass. A failing
  gate is reported, not loosened.
- Do not touch specs/campaign/*.yaml or prereg/ after the freeze tag.

## Commands
- `make elfs` build all firmware
- `make test` unit tests; `make lint` lint
- `make facts-check` (runs scripts/facts_check.py)
- `make gate-V1` ... `make gate-V8`
- Done = `make test lint facts-check` and the module's gate pass. Paste
  command output; do not summarize it.

## Working style
- Plan first; write the schema/interface before the implementation.
- Small commits, one concern each, message `<module>: <change>`.
- When unsure of a low-level fact, say "unknown" and propose how to
  measure it (objdump, gdb, QEMU log). Never guess.
- Disassembly, gdb output and memory dumps go to scratch/ as files and
  are referenced by path.
