# PPE: Panic-Point Enumeration for Hopter

Thesis codebase. PPE answers one question about [Hopter](https://github.com/hopter-project/hopter), a Rust embedded OS that recovers a panicked task by unwinding it and restarting it:

> If a task panics at *any* panic-capable point of a workload, does recovery leave the system safe, live and consistent?

The method is exhaustive: find every point in the compiled firmware where a panic can occur, replay the run under QEMU, force a panic at each point, and judge the outcome with an oracle that reads only RAM, memory traces and the instruction count.

The research design is in `docs/proposal.md`. The engineering design is in `docs/blueprint.md`. This README covers how to build, run and extend what exists.

## How it works

```
firmware (Rust, Hopter)  ->  scanner  ->  golden run  ->  injector  ->  oracle  ->  campaign dataset
 4 configs x hog x depth     sites       icount per      QEMU + GDB      4 predicates   Parquet + manifest
                                         (site, k)       force a panic   + derived label
```

1. **Firmware** (`firmware/`): the F10 workload. Three tasks (HIGH, MED, LOW) share one Hopter `Mutex`. The config feature picks the spawn mode and the environment features add load.
2. **Scanner** (`host/ppe/scanner`): disassembles the ELF and finds panic sites from the `.text` section. It reports sites per class (S1 to S4, see `adr/ADR-002`).
3. **Golden run** (`host/ppe/inject/qemu_replay.py`): an uninjected run under the memtrace plugin. It records the instruction count at every execution of every site.
4. **Injector**: starts a fresh QEMU, stops at the k-th execution of a site through GDB-RSP, snapshots the task and mutex state, diverts execution to the unwinder entry, and runs to the exit or the guest-time horizon (2x the build's golden-run instruction count, `adr/ADR-005`).
5. **Oracle** (`host/ppe/oracle`): a pure function, `classify(record, trace, golden, final, owner_addr) -> Outcome`. It never reads heartbeat counters or target logs.
6. **Campaign** (`host/ppe/campaign`): runs every (build, site, k) in a deterministic order, checkpoints each run as a Parquet shard, and merges them into one dataset and a manifest.

## Firmware matrix

Exactly one config feature per build:

| Config | Meaning |
|---|---|
| `B0` | tasks are not restartable |
| `B1r` | restartable, concurrent restart opted out (`spawn_restartable_no_concur`) |
| `B1c` | restartable, default concurrent restart (`spawn_restartable`) |
| `B2c` | same spawn mode as `B1c`; the dirty-flag wrapper from the blueprint is **not implemented yet** |

Two independent environment features:

| Feature | Effect |
|---|---|
| `hog` | adds a CPU-bound task at priority 7 (between MED and LOW) that never touches the mutex. It spins a fixed burst per period, then sleeps, so the run still terminates |
| `deep` | runs the locked increment six `#[inline(never)]` frames below `body`, with the guard held across all six frames |

With neither feature on, the four baseline ELFs are byte-identical to their verified builds. All environment code is feature-gated and appended below the baseline code. Do not insert lines above it: the ELFs embed panic source line numbers.

`make elfs` builds all 16 variants into `build/thumbv7em-none-eabihf/<config>[-hog][-deep]/f10.elf`.

## Requirements

- Linux with `qemu-system-arm` 6.2.0 and `glib-2.0` development files (for the plugin)
- The patched Rust toolchain installed as `segstk-rust` (`toolchain/install.sh`, pinned by hash in `toolchain/hopter-rustc.lock`)
- `third_party/hopter` checked out at the pinned commit (`docs/facts.md`, FACT-000)
- [`uv`](https://docs.astral.sh/uv/) and Python 3.12 or newer

## Quick start

```sh
git submodule update --init          # Hopter at the pinned commit
make elfs                            # 16 firmware variants
make -C plugins/memtrace             # QEMU memtrace plugin (memtrace.so)
make facts-check                     # every FACT cited in code exists and is verified
uv run --project host pytest host/tests/        # unit tests
make gate-V5                         # a validation gate (V1..V5 and V9 exist)
```

## Running a campaign

A campaign is described by a JSON spec. `specs/campaign/matrix_16.json` is the full 16-cell matrix:

```sh
uv run --project host python -m ppe.campaign \
    --spec specs/campaign/matrix_16.json --root data --workers 7
```

| Flag | Default | Meaning |
|---|---|---|
| `--spec` | required | campaign spec (JSON) |
| `--root` | `data` | output directory |
| `--plugin` | `plugins/memtrace/memtrace.so` | memtrace plugin |
| `--workers` | physical cores minus one | one QEMU per worker, each pinned to its own physical core |
| `--tool-version` | `git describe --tags --always --dirty` | recorded in every row |

Spec fields: `name`, `builds` (config, `env: {hog, depth}`, ELF path), `funcs` (demangled function names to enumerate), `classes`, `ks` (which occurrences to inject), `horizon_s`.

Output under `--root`:

```
campaign_runs.parquet   unified dataset, one row per run (fixed Arrow schema)
manifest.json           spec hash, plugin hash, per-build build_id and counts, dataset hash
shards/<build_id>/      one atomic Parquet file per finished run (the checkpoints)
work/                   scratch for in-flight runs (discarded on every start)
```

Behaviours to rely on:

- **Resumable.** A rerun skips every shard that validates. Delete a shard to redo that run.
- **Loud on inconsistency.** A shard with the wrong schema, build, tool version, or one outside the work list stops the campaign.
- **Atomic.** A shard is written to `.tmp`, fsynced, read back and compared, then renamed.
- **Deterministic order.** Matrix order (config, then `hog`, then `depth`), then site, then `k`, independent of the spec's order.
- **Unique keys.** `(build_id, site_id, k)` is unique. `build_id` is the ELF's SHA-256, and `site_id` embeds the site address.
- **`T0a` reruns.** A run whose panic never reached the unwinder is retried up to twice, then kept with `terminal = T0a`.

## The oracle

What each run is judged on, and what is deliberately left empty (details in `pilot/P05_oracle_derivability.md`):

| Field | Status |
|---|---|
| `s_state`, `l_others`, `max_blocked_icount`, `t0` to `t3`, `terminal`, `label` | derived |
| `l_replacement`, `recovered` | derived for restartable configs, `None` for `B0` |
| `s_read` | derived by the two-pass oracle (`host/ppe/oracle/two_pass.py`, `read_verdicts()`): `True` when no accepted read at `o1_read_return` violates Inv_o. A point with no return stop is `True` by default. In `results/E1/points.jsonl` it is `True` for all 396 valid points and `None` for the 12 oracle-invalid points |
| `s_isolation` (`s_iso`) | derived by the two-pass oracle, against the stop-matched control (`adr/ADR-004`); `None` in the single-pass classifier |
| `d_out`, `missed_deadlines`, `detected`, `t4` | `None`: the available evidence cannot decide them |

Footnote: `s_isolation` is the single-pass classifier's field and stays `None`. `s_iso` is the two-pass predicate on the oracle record (`Omega.s_iso`), derived by comparing the injected run with the stop-matched no-fault control. They are different fields, not the same value computed twice.

## Rules of the repo

These are enforced by `CLAUDE.md`, `scripts/facts_check.py` and the gates:

- **FACT ledger.** Every claim about Hopter, QEMU or the board that code depends on lives in `docs/facts.md` with a source location, and code cites it as `FACT-xxx`. Unverified behaviour is never coded against.
- **One QEMU launcher.** `host/ppe/qemu/launch.py` is the only place a QEMU command is built. It always passes `-icount shift=0,align=off,sleep=off` (`adr/ADR-003`).
- **No timing claims from QEMU.** Times are instruction counts. A *hang* is decided by a guest-time horizon of 2x the build's golden-run instruction count (`adr/ADR-005`), so machine load cannot create false hangs. A 600 s wall-clock guard only catches harness crashes and is reported as an error, never as a hang. Wrap long runs in `systemd-inhibit` so a suspend does not kill them.
- **Frozen inputs stay frozen.** `specs/campaign/*` and `prereg/` are not edited after the freeze tag, and validation expectations are never loosened to pass a test.
- **Strict typing.** `mypy --strict` with no `# type: ignore`.

## Quality gates

```sh
python3 scripts/facts_check.py
uv run --project host ruff check host/ppe
uv run --project host mypy --config-file host/pyproject.toml --strict host/ppe
uv run --project host pytest host/tests/ validation/test_V9_campaign.py validation/test_V7_abstraction.py validation/test_V8_lite.py
```

| Gate | Checks |
|---|---|
| V1 | boot and baseline determinism |
| V2 | static scanner finds the expected sites |
| V3 | memtrace plugin is deterministic |
| V4 | injection harness and Task layout |
| V5 | oracle on real and corrupted runs |
| V7 | abstraction measurements (`pilot/V7_abstraction.md`) |
| V8-lite | seeded bug 1 positive control (`pilot/V8_lite.md`): PASS |
| V9 | campaign mechanics: resume idempotency, unique keys, no missing derivable fields, schema validation, core pinning |

Gate numbering follows proposal revision 8: V1–V5, V2′, V3′, R, V6, V7, V8-lite, V9. The campaign-mechanics gate that used to be called V7 is now **V9**. Gates R, V2′ and V3′ are implemented and pass:

- **R** (`pilot/R_scanner_benchmark.md`): scanner recall and precision 1.000 in all 16 setting-and-class rows (the claim is scoped to `firmware/bench/` and this toolchain).
- **V2′** (`pilot/V2p_equivalence.md`): every injected/natural pair passed, 0 failures in P 32, Pd 52, X 32 and E 52 pairs (95% upper bounds 8.9%, 5.6%, 8.9%, 5.6%).
- **V3′** (`pilot/V3p_calibration.md`): 15 of 15 criteria pass; the oracle agrees with the reference model on 372 reads over 96 cells, with 0 false negatives and 0 false positives, and 0 of 96 cells are oracle-invalid.

V3′ executed 5 of the 1,000 required golden runs per config. The other 995 are inferred, not measured: under `adr/ADR-003` (`-icount shift=0,align=off,sleep=off`) an identical firmware, stop schedule and injection give a byte-identical trace, and the 5 runs gave one distinct Pass-2 trace per config. Marker stops are covered by the 96-cell matrix (Pass 2 with stops against Pass 1 without) and by `FACT-TICKSTOP` (every stop advances the tick). `PPE_V3P_GOLDEN_RUNS=1000` executes all of them (about an hour).

f10m oracle coverage: V5 itself runs on f10 builds only and was not re-run on f10m. The f10m builds are covered by `validation/test_V1_f10m.py` (boot determinism, site inventory, f10 baseline bytes), the two-pass oracle gates above, `validation/test_V8_lite.py` (`S_read` fires on the seeded f10m build and not on the unseeded one) and `validation/test_E1_record.py` (the committed E1 record is self-consistent). V6 (QEMU against hardware) is outside paper 1.

## E1 record campaign

Status: **complete**. Frozen by the annotated tag `prereg-E1-v1`. The frozen spec is `docs/preregistration_E1.md` plus the E1 plan and runner in `host/ppe/campaign/` (`e1run.py` refuses to start if they differ from the tag). `specs/campaign/matrix_16.json` is the earlier f10 spec; it is present at the tag but E1 does not read it. Protocol: `adr/ADR-004`, `ADR-005`, `ADR-006`.

- 516 points planned over 12 f10m builds: 408 ran, 108 were unreachable, 0 harness errors. 12 of 408 points (2.9%) are oracle-invalid, inside the 5% budget.
- Data: `results/E1/points.jsonl`, with `meta.json` and the sha256 `manifest.json` (dataset and every ELF). Analysis: `results/E1_report.md`, `results/E1_stats.json`, `results/E1_points.csv`.
- The paper leads with **H3** and reports it as it came out. Its precondition holds (4 failing signatures, one at 4 points). Part (b) of the preregistered prediction holds (random-25% sampling misses a signature in 32.8% of 1000 resamples, Wilson [0.300, 0.358]; adjusted p = 0). Part (a) fails: hand-placed sites miss at least one signature in 87.5% of resamples, not in every one, so the prediction as a whole is **not supported**. Signature point counts over 396 valid points: 272, 48, 8 and 4 (plus 64 recovered points).
- **H1** is a bounded non-falsification: 0 exposed reads; 24 of 132 valid B1c points exercised a read in the `[S' entry, t3]` window (24 reads in total), one-sided 95% upper bound **0.117** (0 of 24 read-exercised, 0 of 108 not exercised). The unconditional bound, 0.022 over all 132 points, is for completeness only. B1r had no read-exercised point, so the paired B1c-vs-B1r test is uninformative. A point with no return stop has `s_read = True` by default. See `results/E1_read_exposure_breakdown.json`.
- **H2** is not measurable from this record. **H4** is a descriptive finding: held-out accuracy 0.666 (22 classes, 11 non-homogeneous) is below the majority-signature baseline 0.686 and the coarse static baseline 0.686 on the same splits (`results/E1_h4_baselines.json`), so the abstraction as built does not predict outcomes beyond the base rate. The non-homogeneous classes show the recorded state omits something that decides the outcome.
- Protocol, hypotheses and the gate-to-artifact traceability table: `results/E1_protocol_addendum.md`. The 995 inferred V3' golden runs: `pilot/V3p_golden_run_inference.md`.
- Known limits: V5 is validated on f10 only (f10m is gated by `test_V1_f10m.py`, V3′, V8-lite and `test_E1_record.py`), and Pass-2 stops shift the cross-task interleaving (`FACT-TICKSTOP`, `adr/ADR-006`), which the report counts per cell.
- Re-run: `host/.venv/bin/python -m ppe.campaign.e1run` (about 5.3 h on 12 cores; refuses to start if frozen paths differ from the tag).

## Layout

```
firmware/         F10 workload (Rust, Hopter): configs and the hog/deep features
host/ppe/         Python package
  schemas/        pydantic records (Site, Point, Outcome, RunRecord)
  scanner/        static panic-site scanner
  qemu/           launcher and memtrace reader
  inject/         GDB-RSP and QMP clients, replay injector
  oracle/         classifier and batch scorer
  campaign/       orchestrator, shards, spec
plugins/memtrace/ QEMU TCG plugin (C)
validation/       gates V1 to V5 and V9
specs/campaign/   campaign specs
docs/             blueprint, proposal (rev 8), FACT ledger; archive/ holds rev 5
adr/              architecture decision records
pilot/            source-cited evidence behind the facts
```

## Not done yet

- `B2c` (the dirty-flag wrapper) and V6 (hardware) are out of scope for paper 1, as are the board target (`bsp-stm32f412`) and the hardware injector.
- V5 has not been re-run on f10m, and H2 is not measurable from the E1 record.
- `d_out`, `missed_deadlines`, `detected` and `t4` stay `None`: they need frames or object values the current evidence does not contain.
