---
description: Triage a cluster of campaign runs by signature
argument-hint: <campaign> [signature]
allowed-tools: Read, Grep, Glob, Bash(python3:*), Bash(uv run:*), Write(scratch/*)
---

Triage `$ARGUMENTS` (campaign dir under `results/`, optional signature).

1. Read the campaign `manifest.json`; confirm ELF hashes and the frozen config hash match before using any run.
2. Cluster runs by `signature` (outcome tuple, site class, last progress marker, sigma). Pick one representative per cluster, two if the cluster exceeds 50 runs.
3. For each representative emit a triage-sheet row: signature, cluster size, Site, Point (k, n), Outcome tuple, derived label, and the exact replay command (via `host/ppe/qemu/launch.py` parameters; never a hand-written QEMU line).
4. Judge only from RAM snapshots, memtrace log, UART/GPIO stream, and icount. Never use heartbeat counters or target logs as evidence.
5. Record label and time spent toward the 50-hour triage cap. Write the sheet to `scratch/`; do not modify `results/` or `prereg/`.
