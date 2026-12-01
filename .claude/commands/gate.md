---
description: Run a validation gate (V1..V8) and report the raw result
argument-hint: V1..V8
allowed-tools: Bash(make:*), Read, Grep
---

Run gate `$ARGUMENTS`.

1. Confirm `$ARGUMENTS` is one of V1..V8; otherwise stop and say so.
2. Run `make test lint facts-check` then `make gate-$ARGUMENTS`. Paste the command output verbatim; do not summarize it.
3. If a gate fails, report which assertion failed and the numbers involved. Do NOT edit `validation/` expected values, loosen thresholds, or skip tests. Propose causes, then stop and wait.
4. If the gate has no suite yet or needs an unverified FACT, report that instead of stubbing anything.
