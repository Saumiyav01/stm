Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

Hopter Panic-Point Enumeration — Software
Blueprint & Claude Code Playbook
​Dec 1, 2026 · ​sam

> **Revision 8 alignment (supersedes the sections it names; this block wins on conflict).**
> Canonical research design: `docs/proposal.md` (rev 8). Revision 5 is in `docs/archive/proposal_rev5.md`.
> Pilot evidence is untouched: `firmware/src/main.rs` and `data/manifest.json` (128 runs, prologue injection only).
>
> **Gate numbering (rev 8, Section 9):** V1–V5, V2′, V3′, R, V6, V7, V8-lite, V9.
> | Gate | Meaning in rev 8 | Suite |
> |---|---|---|
> | V1–V5 | as in Part 1 (boot determinism, scanner, memtrace, injection, oracle); V1 and V5 are rerun on `f10m` with the schedule check on the Pass-2 trace | `validation/test_V{1..5}_*.py` |
> | V2′ | injection equivalence: (P, X) concurrent with R; (Pd, E) after R | not yet written |
> | V3′ | oracle calibration incl. determinism-under-stops and per-marker-kind SysTick shift | not yet written |
> | R | scanner recall on the benchmark crate, after the five scanner fixes | not yet written |
> | V6 | QEMU vs hardware, outside paper 1 (P9) | not yet written |
> | V7 | abstraction measurements (state class, proposal Section 3.3). **Not** the old blueprint "triage homogeneity" and **not** campaign mechanics | not yet written |
> | V8-lite | seeded bug 1 only (publish-before-write in O1); bugs 3 and 4 deferred | not yet written |
> | V9 | campaign mechanics (former V7): resume idempotency, unique keys, derivable fields, schema validation, core pinning | `validation/test_V9_campaign.py` |
>
> **Phases (replace the serial P0–P7 chain for new work).** Three parallel workstreams join at `f10m`:
> - **P8a** (workstream A, oracle): ADR-004 two-pass replay, calibration firmware, V3′, V2′(P, X).
> - **P8b** (workstream B, scanner): five scanner fixes, benchmark crate, compiler variation, decision-point triggers, gate R, V2′(Pd, E).
> - **P8c** (join): `f10m` (O1 only), stop-matched controls, V1 and V5 rerun, E1 dry run (also measures the H2 bound); exit gates V1, V5, V7.
> - **P8d**: V8-lite, triage, H1–H3 statistics, preregistration, freeze tag, E1 record run.
> - **P9** (outside paper 1): STM32F412 spot-check, V6.
>
> **Removed from paper 1 (moved to proposal Section 13):** O2 (`StagedObj`, `O2Guard`), both readers, the `B2c` configuration (dirty-flag wrapper), RQ3, V-ORD, the Loom model, the heartbeat-lies fixture and the bit-band mapping. Wherever the text below describes `O2`, `B2c`, `RQ3` or the heartbeat-lies test as in scope, read it as deferred. The `B2c` ELF variants already built for the pilot remain as pilot artifacts; `f10m` has O1 only and three configs (B0, B1r, B1c). The `-hog`/`-deep` matrix is unchanged.
>
> **ADR-004 (two-pass replay oracle, proposal Section 5.1).** Replaces any plan to upgrade QEMU to 9.2.0 for value access (that route is now ADR-004b, an optional speed-up). Pass 1 injects and runs the memtrace plugin v1, recording PC hit counts and marker icounts. Pass 2 repeats the run with the same injection and locates each marker (`o1_read_entry`, `o1_read_return`, `t3`, horizon) by **breakpoint on the marker PC**, never by Pass-1 icount; the only GDB action at a stop is a memory read of the watched ranges. Pass-1 icount is a sanity bound of 188 × stops + ε (FACT-RSP, approximate; ε from V3′). Every run in a comparison, including its stop-matched control, uses the same stop schedule. A run is `oracle-invalid` (never a recovery failure) if a marker PC is hit an unexpected number of times, a hit leaves the sanity bound, or the determinism check fails on a marker-independent predicate; invalid rate is capped at 5% per cell (preregistered) and always reported. The determinism check does not cover `S_read`; that rests on V3′ calibration cases. Cost: at least 2× the runs of a one-pass design. `oracle/` still never reads heartbeat counters or target logs. The ADR file `adr/ADR-004-two-pass-replay.md` is a separate step.

How to read this blueprint
The build is six modules in three languages: Rust for firmware, Python for host tooling, C
for one QEMU plugin. Every module ends in an automated gate (V1–V5, V2′, V3′, R, V7, V8-lite, V9; see the rev 8 block above) that must pass on
deterministic QEMU before the next module starts.
Fixed now: repo layout, schemas, module boundaries, gate definitions, Claude Code
workflow. None of these depend on Hopter internals.
Pilot-dependent ( [verify] ): anything touching Hopter's opt-out API, prologue
pattern, unwinder entry, lock/task layout, priority inheritance, and whether mps2an386 boots it. These are stubbed behind interfaces and filled only after P0 records a
source-cited fact.
Rule carried from proposal §5: an unverified Hopter behaviour is never coded against.
Code that needs one fails loudly ( compile_error! , NotImplementedError ) until the
fact ledger (Part 2.1) holds a verified entry.
Grounding: Hopter is published as the hopter crate (0.3.1 on docs.rs, target thumbv7emnone-eabihf ), source at github.com/hopter-project/hopter, and needs a customized Rust

compiler that adds a prologue to every function. Pin both by commit hash in P0.

Part 1 — Modular software implementation
Repository layout
One monorepo, ppe/ (panic-point enumeration), with Hopter vendored as a pinned git
submodule so every result is traceable to one commit.
ppe/
├── CLAUDE.md

# rules for Claude Code (Part 2.1)

├── .claude/
│
├── settings.json

# permissions, hooks

│
├── commands/
│
└── agents/
├── docs/

# /gate, /pilot-q, /fact, /triage
# reviewer, hopter-source-auditor

│

# FACT ledger: every Hopter claim +

├── facts.md

Page 1 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

file:line@commit
│
├── pilot/Q1..Q7.md

# P0 answers with evidence

│
└── adr/
├── third_party/
│
├── hopter/

# architecture decision records

│
└── qemu/
headers)

# submodule, pinned tag (plugin API

# submodule, pinned commit

├── toolchain/
│
├── hopter-rustc.lock
│
└── install.sh

# URL + sha256 of the customized compiler

├── firmware/
│
├── Cargo.toml

# Rust, no_std, thumbv7em-none-eabihf
# workspace

│
├── bsp-qemu-an386/
script
│
├── bsp-stm32f412/

# vector table, UART0, SysTick, linker

│
│

# O1, O2, S, C, M; config features B0..B2c
# compiled-out unless feature "hooks"

├── f10-workload/
└── test-hooks/

├── host/

# board init, USART, GPIO, DWT check

# Python 3.12 package "ppe"

│
│

├── pyproject.toml
└── ppe/

│

├── schemas/

# pydantic models = JSON Schema source of

truth
│

├── elf/

# symbols, DWARF types, disassembly, call

├── scan/
├── qemu/

# Module 3a: static site scanner
# launcher, QMP + GDB-RSP clients, icount

├── golden/

# Module 3b: golden tracer, sigma reader

│
├── inject/
extractor

# Module 4: QEMU + hardware injectors, V

│

# Module 5: invariants, snapshots, stream,

graph
│
│
control
│

├── oracle/

classifier
│
├── hw/

# probe-rs / OpenOCD drivers, UART sniffer

│

├── campaign/

# Module 6: orchestrator, sharding, resume

│
│

├── triage/
└── stats/

# signature clustering
# sign tests, Wilson, E5 resampling

├── plugins/memtrace/

# C, QEMU TCG plugin -> libmemtrace.so

├── specs/
│
│

├── invariants.yaml
├── regions.yaml

# O1/O2/kernel predicates, by symbol
# region R: entry symbol, window

│

└── campaign/E1.yaml ...

# frozen experiment configs

├── validation/
builds

# V1..V8 as pytest suites + seeded-bug

├── prereg/

# pre-registration text + config hashes

Page 2 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

├── results/

# gitignored raw; manifests committed

├── analysis/
├── env/

# notebooks -> figures/tables for thesis
# flake.nix, Dockerfile, lock files

└── Makefile

# single entry point: make gate-V1 etc.

Component

Language

Key libraries

Why

Firmware, workload,
hooks

Rust
(Hopter's
compiler)

hopter, cortex-m, a
HAL for STM32F4

Required by Hopter

ELF/DWARF/disassembly

Python

pyelftools, capstone
(Thumb-2),
networkx

Fast iteration;
capstone handles
Thumb-2

QEMU control

Python

own GDB-RSP client,
QMP over socket

Small, inspectable;
avoids pygdbmi
parsing drift

Memory-read tracing

C

QEMU plugin API
( qemu-plugin.h )

Only supported way
to see every guest
load

Oracle, campaign, stats

Python

pydantic, pyarrow,
scipy, statsmodels

Typed records,
Parquet output, exact
tests

Hardware

Python + CLI

probe-rs (or
OpenOCD), pyserial,
sigrok

Breakpoints and
external capture

Shared data schemas
All modules exchange six record types, defined once as pydantic models in
host/ppe/schemas/ and exported to JSON Schema. Every record carries build_id (ELF

SHA-256) and tool_version (git describe) so no result can be joined to the wrong binary.
class Site(BaseModel):
site_id: str

# Module 3a output, sites.jsonl
# "E:0x0800_1a3c"

cls: Literal["P","E","X","D"]
addr: int

# address of the branch/call that diverts

to panic
panic_target: str
# symbol reached, e.g.
core::panicking::panic_bounds_check
func: str; src: str | None

# demangled function, file:line from DWARF

Page 3 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

in_drop: bool

# reachable only from drop_in_place /

Drop::drop
region: str
class StateClass(BaseModel):
held_locks: list[str]

# region id from regions.yaml
# sigma(p), read by host from RAM symbols
# multiset of lock symbols held by S

guard_depth: int
unwind_depth: int
in_drop: bool
runnable_prios: list[int]
class Point(BaseModel):

# Module 3b output, points.parquet

site_id: str; k: int

# k-th occurrence in window

n: int

# icount at the site instruction

config: Config; env: Env

# B0|B1r|B1c|B2c ; {hog, depth}

sigma: StateClass
class VVector(BaseModel):
1-8)

# Module 4, unwinder-visible state (items

regs: dict[str, int]

# r4-r11, sp (+ s16-s31 if FP context live)

frames: list[tuple[str,int]]

# (function, CFA) top -> entry

landing_pads: list[int]
live_drops: list[str]
locks: list[str]
task_flags: dict[str, int]

# IN_DROP, OVERFLOWED, stack boundary

task: dict

# prio, state, stacklets

sched_effects: dict

# demotion, replacement clone, refcounts

class Outcome(BaseModel):

# Module 5 output, one per run

s_state: bool; s_read: bool; s_isolation: bool
l_others: bool; l_replacement: bool; max_blocked_icount: int
d_out: int | None; missed_deadlines: int
recovered: bool | None

# None for B0

terminal: Literal["none","T0a","T0b","hang","reset"]
detected: bool
t: dict[str, int | None]

# t0..t4 in icount (QEMU) or cycles (HW)

label: str

# derived, never primary

class RunRecord(BaseModel):

# Module 6, results/<campaign>/*.parquet

run_id: str; point: Point; outcome: Outcome
signature: str

# hash(outcome tuple, site, last progress,

sigma)
seed: int | None; wall_s: float; qemu_cmdline: str

Page 4 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

Storage: JSON Lines for small artifacts that humans diff (sites, facts), Parquet for points
and runs. A manifest.json per campaign lists file hashes, ELF hashes and the frozen
config hash.

Module 1 — Pinned toolchain and dual-target build
Output: two bit-reproducible ELF families (QEMU, board) per configuration, plus a hooksoff/hooks-unfired pair for V4. Gate: two clean builds produce identical ELF hashes; QEMU
build prints a boot banner on UART0.
1.1 Pinning
third_party/hopter submodule at one commit; record it in docs/facts.md as FACT-

000.
toolchain/hopter-rustc.lock : download URL, sha256, rustc -vV output.
install.sh refuses to proceed on hash mismatch and installs as a rustup custom

toolchain ( rustup toolchain link hopter <path> ).
firmware/rust-toolchain.toml names hopter ; .cargo/config.toml fixes target
= "thumbv7em-none-eabihf" , -C debuginfo=2 , codegen-units=1 , --remap-pathprefix so paths do not leak into the ELF.

Reproducibility flags: SOURCE_DATE_EPOCH , CARGO_INCREMENTAL=0 , vendored crates
( cargo vendor ) with Cargo.lock committed.
1.2 QEMU target ( bsp-qemu-an386 ) [verify]
Hopter's docs say a new MCU needs a vector table. The BSP supplies it, the linker
script for the AN386 memory map, CMSDK UART0 and SysTick init. Pilot Q1 confirms
the addresses from QEMU's mps2.c source, not from memory.
Canonical launch line, held in host/ppe/qemu/launch.py and nowhere else:
qemu-system-arm -M mps2-an386 -nographic -kernel f10.elf \
-icount shift=0,align=off,sleep=off -rtc clock=vm \
-serial file:uart0.log -S -gdb unix:gdb.sock,server,nowait \
-qmp unix:qmp.sock,server,nowait \
[-plugin ./libmemtrace.so,ranges=...] [-d nochain -D trace.log]

shift=0,sleep=off makes the virtual clock a pure function of instructions retired, so

SysTick, and therefore preemption, is deterministic. V1 is the proof.
1.3 Board target ( bsp-stm32f412 )
Same workload crate, different BSP feature. USART on a pin wired to the external
sniffer; two GPIOs as job outputs (O1 publish toggle, C frame strobe).

Page 5 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

Boot self-check, run once and printed: read DWT_CTRL , check bit 25 (NOCYCCNT) is
0, set DEMCR.TRCENA , enable CYCCNT . If NOCYCCNT is set, halt with a distinct GPIO
pattern. QEMU does not emulate DWT, so this code is board-only ( #[cfg(feature =
"board")] ).

1.4 Feature flags
Feature

Effect

Used by

qemu / board

Selects BSP (mutually exclusive,
compile_error! if both)

All

cfg-b0 cfg-b1r cfg-b1c

Module 2

cfg-b2c

Spawn mode of S; B2c adds dirty-flag
wrapper

hog

Spawns M

E1 env
factor

deep

6-frame nested guard path

E1 env
factor

hooks

Links test-hooks crate (timing-mode
injector)

E4, V4

natural-p natural-e

Test-only natural triggers (tight stack limit,
bad index)

V2

seeded-bug-1..5

Deliberate recovery bugs

V8

Exactly one cfg-* per build, enforced by a build.rs check.
make elfs builds the full matrix (4 configs × 2 envs × 2 targets + validation variants)

into build/<target>/<features-hash>/f10.elf with a build.json sidecar.
V4 support built here: with hooks on, each hook is if HOOK_ARMED.load(Relaxed) ==
SITE_ID { … } reading a static the host writes. Hooks-off and hooks-unfired builds differ

in code, so V4 compares externally observed behaviour (UART stream, invariant
snapshots, per-task progress at matching checkpoints), not raw icount. Document this
choice in an ADR; it is the honest reading of “identical golden traces”.

Module 2 — F10 workload
Output: one f10-workload crate whose behaviour is fully periodic and observable from
outside. Gate: V1 (100 identical golden runs per config × env) and a golden UART stream
committed as specs/golden/<cfg>-<env>.frames .
2.1 Shared objects (statics with stable, #[no_mangle] symbols the oracle reads)

Page 6 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

O1_RING: Mutex<Ring<Record, 16>> . Update = write slots[w] (seq, payload[8],

crc) then publish w . Invariants: r,w < 16 ; every slot in [r,w) has a valid crc; seqs
consecutive.
O2: StagedObj { committed: [u32;8], commit_mark: u32, staging: [u32;8],
checksum: u32 } . Update opens O2Guard , mutates committed in place across

several steps, recomputes checksum , writes commit_mark , then guard.commit() .
Drop for O2Guard restores the snapshot if not committed. Invariant:
checksum(committed) == commit_mark .

Use plain statics with interior mutability only through Hopter's primitives; no unsafe
except where the oracle needs a fixed address, and then document it.
2.2 Tasks
Task

Priority

Period

Body

Output channel

S (producer)

p (highmid)

T_S

Region R: lock
O1, update;
open O2
guard, update,
commit

none directly

C
(consumer)

above M

T_C

Read O1 and
O2, emit frame

UART frame
seq,o1_digest,o2_digest,crc ;

GPIO strobe
M (hog,
hog )

medium,
below S
and C

busy

CPU spin with
a progress
counter in
RAM

none (heartbeat not used by
oracle)

W (witness,
optional)

low

T_W

Emits a fixed
frame

UART, proves S-isolation

deep makes R descend through f1..f6 , each holding a guard, so unwinding crosses

6 landing pads. Shallow keeps everything in one frame.
Region R is the body of S between two marker functions ppe_region_enter() /
ppe_region_exit() marked #[inline(never)] . The host finds the window by these

symbols, so the target needs no instrumentation.
Panic sites inside R come naturally: slice indexing (E), checked arithmetic in debugassert mode (E), .unwrap() on the lock result (E), one explicit assert! on ring
capacity (X), and every call prologue (P).
2.3 Configurations [verify] for B1r

Page 7 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

B0: spawn S non-restartable.
B1r: restartable with concurrent restart opted out. The API name is unknown until
pilot Q2; code it as spawn_s_b1r() that is unimplemented!() until FACT-B1R exists.
B1c: restartable, default concurrent restart.
B2c: B1c plus Dirty<T> wrapper: enter() sets DIRTY_O1 / DIRTY_O2 before
mutation; the guard clears it only on normal exit. Accessors in C and S′ check the flag
and emit a DETECT UART frame. Zero kernel support, as the proposal requires.
2.4 Determinism rules for the workload
No reads of uninitialized RAM, no address-dependent hashing, no timer reads except
SysTick tick count.
C's frames depend only on O1/O2 contents and its own sequence number, so the
golden stream is a pure function of the schedule.
Every period ends at a known symbol ( ppe_period_end ), which gives the oracle
checkpoints for the K = 10 recovery test.

Module 3 — Static scanner and golden tracer
Output: sites.jsonl (Σ) and points.parquet (P with n and σ) per config × env. Gate:
every site in a hand-written oracle list for a toy region is found; golden points are identical
across 10 reruns; unresolved indirect calls are listed, never zero by accident.
3a. Static scanner ( ppe scan --elf f10.elf --region R )
1. Load symbols and DWARF with pyelftools; disassemble .text with capstone in
Thumb mode, function by function using symbol sizes.
2. Build the call graph from bl / blx immediates. Register-indirect calls ( blx rN , vtable
calls) become unresolved edges, later closed from golden traces (3b records actual
targets).
3. Panic sinks: a configurable list in scan/sinks.yaml , matched on demangled names.
Starting set: core::panicking::panic* , panic_bounds_check , panic_const_* ,
core::option::unwrap_failed , core::result::unwrap_failed , assert_failed ,
panic_fmt , slice_*_fail . Verify each exists in the pinned rustc's libcore before

trusting it.
4. Classify each branch that reaches a sink:
E — conditional branch into a block whose only exit calls a sink inserted by the
compiler (DWARF line points into libcore or the operator site).
X — call to panic_fmt / begin_panic whose DWARF line maps to a
panic! / assert! in workload source.

Page 8 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

P — Hopter's prologue check in every function. Pattern is unknown until pilot Q4:
the matcher is a plug-in ( scan/prologue_hopter.py ) generated from objdump of
real functions, with a unit test on 20 hand-verified functions. [verify]
D — any of the above inside code reachable only from
core::ptr::drop_in_place::<…> or <… as Drop>::drop . Note: Hopter's

compiler is documented as avoiding unwinding that starts within a drop handler,
so D sites may be deferred, not taken. Record that as a fact in the pilot.
5. Emit Site records and a coverage report: sites per class, functions reached,
unresolved edges.
Unwind metadata: on thumbv7em the Rust toolchain normally emits ARM EHABI tables
( .ARM.exidx / .ARM.extab ). Which table Hopter's unwinder consumes is a pilot fact. The
scanner reads it only to map landing pads for the V vector, not to find sites.
3b. Golden tracer ( ppe golden --elf … --config B1c --env hog,deep )
Start QEMU halted, connect GDB-RSP. Set software breakpoints at
ppe_region_enter , ppe_region_exit , and every site address in Σ.

Run. On each hit: read icount via the QMP/HMP info path or a guest-invisible
counter (pilot decides; see note), increment k for that site, read σ from RAM by
symbol, continue.
Under -icount shift=0,sleep=off , a GDB halt freezes virtual time, so halting does
not perturb the schedule. V1 checks this claim directly by comparing a run with
breakpoints against one without (UART stream and final snapshot must match).
σ reader ( golden/sigma.py ) uses DWARF types to decode kernel structs: held locks
from Hopter's Mutex owner fields, live-guard depth from the workload's own guard
counter static, unwinding depth and IN_DROP from task-local fields [verify Q5] . If a
layout cannot be decoded, fall back to the behavioural detector the proposal allows
and mark that σ field None .
Output: points.parquet and golden_run.json (UART frames with icount stamps,
snapshots at each ppe_period_end ).
Note on icount: QEMU exposes the instruction counter to the host in several ways
depending on version. Pilot Q1 picks one and records the exact command; do not let
Claude invent an HMP command name. A robust fallback is to count retired instructions in
the memtrace plugin (Module 5) and expose the count over its own socket.

Page 9 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

Module 4 — Injection engines and V extractor
Output: ppe inject that turns one Point plus config into one raw run (snapshots, read
log, UART stream, V captures). Gate: V2 passes for at least one class (proposal Gate C),
V5 shows T0a = 0.
4a. QEMU replay injector ( inject/qemu_replay.py )
1. Fresh QEMU from reset (no snapshots, per proposal §7 step 3).
2. Breakpoint at the site address with a host-side hit counter; continue until hit k. Assert
the icount equals the golden n; mismatch → T0a, abort, rerun.
3. Apply the class action through GDB-RSP register/memory writes:
E / X / D: set pc to the panic block the failing branch targets (from Site.addr 's
branch target), and set operand registers to what the failing condition would hold
where the scanner could determine them (e.g. index ≥ len for bounds checks).
P: make the prologue take its failure path exactly as a real overflow would. Two
candidate mechanisms, chosen in pilot Q4: (a) lower the task's recorded stack
limit in its TCB just before the call, or (b) divert pc to the prologue's failure
branch. (a) is closer to natural and preferred if it works. [verify]
4. Mark t0 = current icount. Continue to horizon H, halting at each checkpoint for
snapshots (Module 5).
5. Confirm injection fired: the unwinder entry symbol must be hit within a bound after
t0; if not → T0a.
4b. V extractor ( inject/vvector.py )
Breakpoints on the unwinder entry and every landing pad address. At each, read
items 1–8 into a VVector : callee-saved r4–r11 and sp; frame chain by walking EHABI
tables; landing-pad sequence; live drop obligations (from the workload's guard
registry static); held locks; task flags; priority/state/stacklets; scheduler effects
(demoted priority, replacement task presence, closure refcount).
Comparator ( inject/vequal.py ) implements the proposal's acceptance rule: items
2–8 identical; item 1 matched on callee-saved regs and sp. Differences in panicmessage argument registers (r0–r3 at entry) are tagged benign-arg automatically
and listed.
4c. Natural counterparts (for V2) — built from natural-p / natural-e features: tight
stack limit for P; a test-only static that forces an out-of-range index for E; an input that
falsifies the assertion for X.
4d. Hardware correctness injector ( hw/bp_inject.py )

Page 10 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

probe-rs (or OpenOCD) sets a hardware breakpoint (FPB) at the site; host counts hits
to k, halting and resuming each time. At hit k apply the same class action via register
writes. This mode halts the core, so it makes no timing claim.
Snapshots: halt at checkpoint addresses (FPB or DWT watchpoint) and read RAM; or,
non-halting, read twice and accept only if both reads agree.
4e. Timing-mode hook injector ( firmware/test-hooks )
10 chosen sites get ppe_hook!(SITE_ID) compiled in; host writes HOOK_ARMED =
SITE_ID and HOOK_K = k over SWD before release. The hook triggers the natural
failing condition (bad index, forced assertion), so the core never halts. t0 and later
events are measured by DWT CYCCNT read externally and by the logic analyzer on
GPIO.
Interface shared by all injectors: inject(point, config, env, horizon) -> RawRun , so
the oracle and orchestrator never know which engine ran.

Module 5 — Oracle and four-predicate classifier
Output: classify(raw_run, golden) -> Outcome , a pure function with no QEMU
dependency, so it is unit-testable on recorded runs. Gate: V3 (planted corruption 100 %
detected, 0 false positives over 1,000 golden runs, heartbeat-lies flagged).
5a. Invariant spec ( specs/invariants.yaml )
objects:
O1:
symbol: O1_RING
type_from_dwarf: true
predicates:

# field offsets resolved from debug info

- name: idx_in_range;
expr: "r < 16 and w < 16"
- name: slots_complete; expr: "all(crc_ok(s) for s in live_slots)"
- name: seq_consecutive; expr: "consecutive(s.seq for s in live_slots)"
O2:
symbol: O2
predicates:
- name: commit_matches; expr: "checksum(committed) == commit_mark"
kernel:
- name: no_orphan_mutex
expr: "not (O1_RING.lock.owner in terminated_tasks)"
layout
fallback:
blocked_bound_icount: 5_000_000

# [verify Q5]

# pilot-derived

Page 11 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

Predicates evaluate in a restricted Python sandbox over decoded structs; helper
functions live in oracle/helpers.py . Target contains no checking code.
5b. Memory-read plugin ( plugins/memtrace/memtrace.c )
Registers a per-instruction memory callback ( qemu_plugin_register_vcpu_mem_cb )
filtered to loads. On each load inside the configured O1/O2 ranges, writes (icount,
pc, addr, size) to a binary log. Also counts retired instructions so it doubles as an

icount source.
Task attribution is done offline: the host maps the reading pc to a function and, via
the scheduler's current-task static captured at the preceding context switch, to a
task.
A read is an S-read violation if at that icount the object's invariant is false. Invariant
state over time is computed by replaying writes to the range (log stores too) on a
shadow copy, so every read is judged exactly, not only at checkpoints.
Instrumentation does not change guest instruction counts; V1 includes a with-plugin
vs without-plugin comparison to show it.
5c. Snapshotter — at fixed icount checkpoints (every ppe_period_end plus t0 + j·Δ), the
injector halts and dumps the RAM ranges named in the spec. Exact on QEMU; doubleread on hardware.
5d. Stream capture and time base — QEMU: UART0 to file, each frame stamped with
icount by the plugin (it sees the UART data-register store). Board: external USB-serial
sniffer or logic analyzer (sigrok) on TX and GPIO, analyzer clock as T3, aligned to DWT
CYCCNT by one GPIO edge at boot.
5e. Classifier ( oracle/classify.py ) — computes each predicate independently:
Field

Rule

S-state

All invariants true at first checkpoint after t3
(unwind done) and at horizon

S-read

No S-read violation by any task in [t0, H]

S-isolation

W's and C's non-faulted frames match golden bytefor-byte

L-others

No other task blocked > B; report max blocked
time, forever vs late

L-replacement

S′ completes first period within bound (n/a for B0)

D-out

t4 − t0, from first correct C frame reflecting S′
output

Page 12 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

Field

Rule

Recovered (R)

K = 10 consecutive periods match golden from
some t_R ≤ t0 + W, S-state true, no reset

Terminal

T0a (no unwinder entry), T0b (no deviation
anywhere), hang (host timeout), reset

Detected

DETECT frame or checksum mismatch frame seen

Derived labels (recovered clean, recovered with exposure, safe but stuck, unsafe but
running, contained) are computed from the tuple in one function and never stored as the
primary result.
Heartbeat-lies test fixture — a validation build where M keeps incrementing its counter
while a seeded fault corrupts O2. The oracle must report S-state false regardless of the
counter; a unit test asserts the counter is not an input to classify .

Module 6 — Validation suite, campaign orchestrator, statistics
Output: make gate-V1 … make gate-V9 (rev 8 numbering) , ppe campaign run specs/campaign/E1.yaml ,
and analysis scripts that regenerate every thesis table from Parquet. Gate: all V-gates
green on the frozen build before pre-registration is filed.
6a. Validation suite ( validation/ , pytest, one file per V)
Gate

Automated check

Pass rule

V1

100 golden runs per config × env; hash
UART stream, all snapshots, point list;
plus with/without plugin and
breakpoints

All hashes identical

V2

≥ 30 sites per class (all if fewer): injected
vs natural, compare VVector and full

Items 2–8 equal, regs+sp equal,
outcomes equal; mismatches triaged
into benign / injector bug / semantic gap

Outcome

V3

Planted-corruption builds (flip a seq,
break checksum, orphan a lock), 1,000
golden runs, heartbeat-lies fixture

100 % detected, 0 false positives, lies
flagged

V4

Hooks-off vs hooks-present-unfired
builds

Identical observable trace (see Module 1
ADR)

V5

Every campaign cell

T0a = 0 or cell rerun automatically

Page 13 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

Gate

Automated check

Pass rule

V7 (superseded by rev 8: triage-homogeneity check is not a gate; V7 is now abstraction measurements)

Partition by (s, σ); representative + 2
random members

≥ 95 % homogeneous or no pruning
claim

V8 (rev 8: V8-lite, seeded bug 1 only)

seeded-bug-1..5 builds (e.g. Drop that

Enumeration finds a violation for each of
the five

skips rollback, guard that never unlocks,
publish-before-write in O1, dirty flag
cleared in Drop, missing crc)

V6 (QEMU vs hardware agreement) belongs to P6 and uses the same harness with the
hardware injector.
6b. Campaign orchestrator ( campaign/ )
Input: frozen YAML (configs, envs, region, horizon H, window W, K, bounds). Its
sha256 must match prereg/hashes.txt or the run refuses to start.
Work list = every Point × config × env, deterministic order, sharded into N workers
( multiprocessing with one QEMU per core; each worker has its own sockets and
temp dir).
Idempotent and resumable: run_id = hash(point, config, env, build_id); finished ids are
skipped; partial runs are discarded.
Per-run timeout → hang . T0a → automatic rerun, max 2, then flagged. Results
appended to Parquet in batches with fsync.
Budget check before starting: measure 50 runs, extrapolate wall time, print it.
6c. Triage ( triage/ ) — signature = hash(outcome tuple, site class, last progress marker,
σ). Cluster, pick one representative (two if cluster > 50), emit a triage sheet with replay
command, and log the label and time spent against the 50-hour cap.
6d. Statistics ( stats/ )
H1: per point, b = only B1c violates S-read, c = only B1r violates; exact two-sided sign
test scipy.stats.binomtest(b, b+c, 0.5) ; report b, c, p.
QEMU counts reported exact, no intervals. Hardware cells: Wilson 95 % ( statsmodels
proportion_confint(method="wilson") ), seeds logged.

E5: resample E1 offline for hand-placed (1 site per task), random 10/25/50 %, full; 1,000
resamples each; plot distinct signatures found vs injections.
Every figure script reads only from results/ manifests, so make figures rebuilds
the thesis exhibits from raw data.

Page 14 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

Part 2 — AI-assisted workflow with Claude
Code
2.1 CLAUDE.md and anti-hallucination guardrails
The core guardrail is a fact ledger: every claim about Hopter, QEMU or the board that code
depends on must exist in docs/facts.md with a source location, and code cites it by ID. A
CI check enforces the link, so an invented API cannot reach main .
Fact ledger format ( docs/facts.md )
| ID | Claim | Status | Evidence | Commit |
|----|-------|--------|----------|--------|
| FACT-000 | Hopter pinned at <sha> | verified | git rev-parse | <sha> |
| FACT-B1R | Concurrent restart opt-out API is `<name>` | unverified | — | —
|
| FACT-PI

| Mutex has priority inheritance | unverified | — | — |

| FACT-P01 | Prologue check sequence is `<asm>` | verified | src/...rs:120;
objdump f10.elf @0x0800_1a3c | <sha> |

Status is verified only with a file:line in the pinned commit, or a reproducible command
and its output saved under docs/pilot/ .
The CLAUDE.md file (repo root)
# PPE — Panic-Point Enumeration for Hopter (thesis codebase)
## Ground truth, in order of authority
1. Source of third_party/hopter at the pinned commit (FACT-000).
2. docs/facts.md entries with status `verified`.
3. Proposal rev 8 (docs/proposal.md) for research design only.
Your training data is NOT a source for Hopter, QEMU plugin APIs,
probe-rs flags, or STM32F412 register addresses.
## Hard rules
- Never call, name, or assume a Hopter API, struct field, symbol,
or behaviour that is not in a `verified` FACT. If you need one:
stop, grep third_party/hopter, quote the lines with file:line,
and propose a new FACT entry. Do not write code against it in
the same step.
- Unverified until proven: priority inheritance, panicking(),
Mutex poisoning, opt-out of concurrent restart, one-restart bound,
RCB panic loop, "when possible" conditions (proposal §5).
- Code depending on an unverified FACT must fail loudly:

Page 15 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

Rust `compile_error!("needs FACT-xxx")`, Python
`raise NeedsFact("FACT-xxx")`. Never stub with a guessed value.
- Every use of a Hopter or QEMU fact carries `// FACT-xxx` or
`# FACT-xxx` on the line. `make facts-check` enforces this.
- QEMU: the only launch command is host/ppe/qemu/launch.py.
Never change -icount flags without an ADR.
- No timing claims from QEMU. Times in QEMU are icount only.
- The oracle never reads heartbeat counters or target logs as
evidence. classify() inputs are RAM snapshots, the memtrace log,
the UART/GPIO stream, and icount/cycles.
- Do not edit validation/ expected values to make a test pass.
A failing gate is reported, not "fixed" by loosening it.
- Do not touch specs/campaign/*.yaml or prereg/ after the freeze tag.
## Commands
- Build all firmware: `make elfs`
- Unit tests: `make test` (pytest host/, cargo test for host-side crates)
- Fact links: `make facts-check`
- Gates: `make gate-V1` ... `make gate-V8`
- Lint: `make lint` (ruff, mypy --strict, cargo clippy -D warnings)
- A task is done only when `make test lint facts-check` and the
module's gate pass. Paste the command output, do not summarize it.
## Working style
- Plan before coding; write the schema/interface first.
- Small commits, one concern each, message `<module>: <change>`.
- When unsure of a low-level fact, say "unknown" and propose how
to measure it (objdump, gdb, QEMU log). Never guess.
- Disassembly, gdb output and memory dumps go to
scratch/ as files and are referenced by path.

Enforcement around CLAUDE.md
.claude/settings.json : allow make , pytest , cargo , arm-none-eabi-objdump ,
gdb-multiarch , qemu-system-arm , git read commands; ask before git push , any
rm -rf , and edits under prereg/ , specs/campaign/ , validation/expected/ .

A Stop or PostToolUse hook runs make facts-check lint so drift is caught at the
end of each turn, not at review.
Subagent hopter-source-auditor (read-only tools): given a claim, it searches
third_party/hopter and returns quotes with file:line or “not found”. Use it before

any new FACT is marked verified.
Subagent reviewer (read-only): reviews each diff against CLAUDE.md hard rules
and the module spec before commit. It has not seen the implementation conversation,
so it is not grading its own work.

Page 16 of 17

Hopter Panic-Point Enumeration — Software Blueprint & Claude Code Playbook

scripts/facts_check.py : every FACT-xxx in code exists; every one used in non-test

code is verified ; every compile_error!("needs FACT…") maps to an unverified
entry.

Page 17 of 17

