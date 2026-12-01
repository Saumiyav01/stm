---
description: Answer a pilot question (Q1..Q7) with source-cited evidence
argument-hint: Q1..Q7
allowed-tools: Read, Grep, Glob, Bash(objdump:*), Bash(arm-none-eabi-objdump:*), Bash(git rev-parse:*), Write(pilot/*), Write(scratch/*)
---

Answer pilot question `$ARGUMENTS` in `pilot/$ARGUMENTS.md`.

1. Read the question's definition in `docs/blueprint.md` and any related `[verify]` markers.
2. Gather evidence only from `third_party/hopter` at the pinned commit (FACT-000), QEMU source, or a reproducible command. Raw disassembly/gdb output goes to `scratch/` and is referenced by path.
3. Write `pilot/$ARGUMENTS.md` with: question, answer, evidence as `file:line` quotes or exact command + saved output, and what remains unknown.
4. Delegate quote-gathering for Hopter claims to the `hopter-source-auditor` subagent.
5. Propose FACT entries (use `/fact`); do not mark any verified here and do not write code against the answer.
Never answer from training data. If evidence is not found, say "unknown" and propose how to measure it.
