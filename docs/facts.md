# Fact ledger

Every Hopter/QEMU/board claim that code depends on lives here. Code cites
it as `FACT-xxx`. Status is `verified` only with a file:line in the pinned
commit, or a reproducible command and its output saved under docs/pilot/.
`scripts/facts_check.py` enforces the links.

| ID | Claim | Status | Evidence | Commit |
|----|-------|--------|----------|--------|
| FACT-000 | Hopter pinned at `<sha>` | unverified | — | — |
| FACT-B1R | Concurrent restart opt-out API is `<name>` | unverified | — | — |
| FACT-PI | Mutex has priority inheritance | unverified | — | — |
| FACT-P01 | Prologue check sequence is `<asm>` | unverified | — | — |
