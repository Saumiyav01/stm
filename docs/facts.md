# Fact ledger

Every Hopter/QEMU/board claim that code depends on lives here. Code cites
it as `FACT-xxx`. Status is `verified` only with a file:line in the pinned
commit, or a reproducible command and its output saved under docs/pilot/.
`scripts/facts_check.py` enforces the links.

| ID | Claim | Status | Evidence | Commit |
|----|-------|--------|----------|--------|
| FACT-000 | Hopter pinned at `6d8b6f635c495c20914431f7bdc4ee1b0e9da375` (v0.3.1) | verified | `git -C third_party/hopter rev-parse HEAD`; pilot/Q1_Q2_Q3.md | 6d8b6f635c495c20914431f7bdc4ee1b0e9da375 |
| FACT-B1R | Concurrent restart opt-out API is `TaskBuilder::spawn_restartable_no_concur` (default restartable is `spawn_restartable`; both gated on feature `unwind`) | verified | src/task/builder.rs:250-256; src/task/task_struct.rs:298-309; src/unwind/unwind.rs:408-410; pilot/Q1_Q2_Q3.md | 6d8b6f635c495c20914431f7bdc4ee1b0e9da375 |
| FACT-PI | Mutex has priority inheritance: on contended `lock()` the waiter ceils the owner's priority (`ceil_priority_from`), restored in guard Drop; one hop to recorded owner, transitivity not shown | verified | src/sync/mutex.rs:155-161,191-199; src/task/task_struct.rs:770-780; src/task/priority.rs:60-68; pilot/Q1_Q2_Q3.md | 6d8b6f635c495c20914431f7bdc4ee1b0e9da375 |
| FACT-P01 | Prologue check sequence is `<asm>` | unverified | — | — |
