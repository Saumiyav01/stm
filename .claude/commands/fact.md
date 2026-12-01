---
description: Propose or verify a FACT ledger entry in docs/facts.md
argument-hint: FACT-ID [claim]
allowed-tools: Read, Grep, Edit(docs/facts.md), Bash(python3 scripts/facts_check.py), Bash(make facts-check)
---

Handle ledger entry: `$ARGUMENTS`.

1. Read `docs/facts.md`. If the ID exists, work on it; otherwise propose a new row with status `unverified`.
2. To mark `verified` you need evidence: a `file:line` in the pinned commit, or a reproducible command with its output saved under `docs/pilot/`. Get it from the `hopter-source-auditor` subagent (SUPPORTED with quotes) or a saved command output. Record the evidence and commit in the row.
3. If evidence is missing or contradicted, leave/set `unverified` and say what is needed. Never verify from memory.
4. After editing, run `make facts-check` and paste the output. If it flags stale `compile_error!`/`NeedsFact` guards for a now-verified fact, list them (do not rewrite code unprompted).
