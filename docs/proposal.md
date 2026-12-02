# PANORAMA

**Panic-point ANalysis with Oracle-verified Recovery Assessment for MCU Applications**

Proposal revision 8 (canonical `docs/proposal.md`): the scoped, first-paper version. Hopter on Cortex-M4 is the case study.

This revision replaces revisions 5, 6 and 7. Those are kept unchanged in `docs/archive/` for history only; where they disagree with this file, this file wins. Audit baseline: repository commit `9d45ac3`. Hopter is pinned at v0.3.1, commit `6d8b6f635c495c20914431f7bdc4ee1b0e9da375` (FACT-000 in `docs/facts.md`; every FACT-xxx id refers to that ledger).

## How to read this document

Every claim carries one label:

| Label | Meaning |
|---|---|
| **[E]** | Established by evidence in the repository or by a source read for this revision: a FACT, a pilot note, a passing gate, a cited source |
| **[D]** | Proposed design, not yet built |
| **[A]** | Assumption the method depends on; tested where possible |
| **[H]** | Hypothesis to be tested by the experiment |

**Status of this revision.** This is a scoped plan, not evidence that the plan works. The oracle calibration, the scanner fixes, the injection equivalence and the F10 workload are future gates. The 128 completed runs (`data/manifest.json`) are **pilot evidence for prologue injection only** [E]; they validate no part of the method. What they did produce is the three measurement findings in Section 1.3.

---

## 1. Contribution, motivation and applicability boundary

### 1.1 What PANORAMA contributes

PANORAMA is a recovery-testing method for runtimes that recover from task panics. The paper claim is:

> **Exhaustive panic-point enumeration, equivalence-gated injection and a value-level oracle, validated on one RTOS and one workload.** [H]

Four parts:

1. **Site discovery** [D]: compiler-aware enumeration of panic sites in an ELF (Section 3, Lemma 1; Section 7).
2. **Dynamic enumeration** [D]: panic points recorded at their *decision instructions* in a deterministic replay.
3. **Equivalence-gated injection** [D]: an injection action per site class, accepted only after field-level equivalence with a natural failure at the runtime's unwinder boundary (Section 6). "Gated" means a class is excluded from headline claims until its record passes. It is not a statistical guarantee: with 30 pairs and no mismatch the one-sided 95% bound on the mismatch rate is 9.5%, and 5.8% with 50 pairs, which the automated harness should use where cheap (Section 6.3).
4. **External value-level oracle** [D]: four recovery predicates (safety, liveness, availability, eventual recovery) computed only from memory values, output frames and a time base the target cannot touch (Section 5).

**Novelty claim** [H, review depth in Section 12]. Unlike library-boundary and source-annotated fault injection (LFI, fail-rs), which inject where a library or developer exposes an error, PANORAMA enumerates the compiler-generated panic decision instructions of the binary. Unlike failure-exploration and crash-testing frameworks (FATE/DESTINI, CrashMonkey), whose failure points are I/O or system-call events in distributed and file systems, its failure points are in-process control-flow diversions into a runtime's unwinder. Its outcome-based compression of the campaign (Section 3.3) refines a known idea: FATE already clusters failures by observed recovery behaviour. Unlike RTOS kernel-state injection (KRONOS), which corrupts data already assumed to have propagated, it injects the diversion itself and judges the recovery. Unlike tools that assume the fault model, it gates each class on field-level equivalence with the natural failure.

**One question for the paper.** *Does exhaustive injection find recovery failures that sampling misses?* (RQ1). The contribution is the answer to RQ1. RQ2 is the validation: it asks the same thing of one concrete system, Hopter, where the result is checkable.

**Case study.** Hopter's concurrent restart, where a replacement task runs while its failed predecessor is still unwinding (F10).

### 1.2 Applicability boundary

PANORAMA applies to a task-based system only if all five conditions hold:

| # | Condition | Hopter status |
|---|---|---|
| A1 | Panic points can be identified in the binary | [E] prologue pattern FACT-P01, FACT-SVC254; sink symbols FACT-SINKS |
| A2 | The runtime has a defined cleanup or unwinding path | [E] `start_unwind_entry`, landing pads (FACT-P01B, FACT-NATP) |
| A3 | A controllable injection mechanism exists | [E] GDB-RSP diversion (FACT-RSP); [D] TLS `unwind_pending` path (FACT-TLS) |
| A4 | Recovery state can be observed from outside the target | [E] `Task` and `Mutex` offsets (FACT-OFF); [D] marker-time memory reads (Section 5) |
| A5 | Natural and injected failures can be shown equivalent | [D] Section 6 |

**Out of scope:** abort-only runtimes (nothing to judge); systems whose task state cannot be observed externally; runtimes with no injection adapter; DMA-driven state; multicore systems; timing claims from emulation.

### 1.3 Motivation: what the pilot already measured

These findings come from reading Hopter and from the pilot, and they motivate the method. Each is [E] unless marked.

1. **A pattern-only inventory undercounts the sites.** Counting `svc 255` prologues finds 72 sites. The binary has 27 more prologues ending in `svc 254` (drop context), 99 in total, so the plain pattern misses 27 of 99 (27%). The 103 instructions that load the TLS base also include 4 uses in PendSV and SVCall that are not prologues (FACT-SVC254, `pilot/P06_prologue_gap.md`).
2. **Naive injection at drop-context sites is not equivalent to the natural failure.** The natural path defers the panic by setting `unwind_pending = 1`; a PC diversion skips that step (FACT-SVC254, FACT-TLS, `host/ppe/inject/qemu_replay.py` always writes `PC := start_unwind_entry`).
3. **Breakpoint stops perturb the system under test.** Each stop shifts the SysTick phase by about 188 instructions (FACT-RSP), so a run with stops is not comparable to an unstopped golden run without a stop-matched control.

These three measurement failures are the reason for the scanner fixes, the equivalence gate and the stop-matched controls. The paper opens with them and presents PANORAMA as the fix.

### 1.4 Relation to Hopter's own evaluation

Hopter's MobiSys 2025 evaluation (its Section 6) was read for this revision [E, source: par.nsf.gov/servlets/purl/10618199]. What it contains and what it does not:

- **Fault injection is a handful of hand-picked faults.** §6.2.3 triggers one out-of-bounds write in a client task that holds a lock, and shows the lock released through the guard's drop handler and the task restarted. §6.3.3 injects panics into an interrupt handler and flight tasks on a drone, and tests a `panic!()` and stack overflows after 4 and 10 recursions in the Stabilizer. §6.4 tests one buffer-overflow fault in the IoT gateway's Console task. No injection counts or repeated trials are reported for recovery.
- **It measures restart latency.** Table 4 reports recovery latency with and without concurrent restart. Concurrent restart keeps latency roughly constant (about 190 µs) as depth grows, against 197 to 402 µs without it.
- **It does not check safety or liveness during concurrent restart.** No experiment runs a restarted instance alongside an unwinding one, and there is no verification or model checking. §4.2.2 argues that Rust ownership prevents races between the two instances and says applications can opt out to avoid seeing inconsistent data. That argument is what H1 tests.
- **Closest overlap:** the §6.2.3 lock-release result is the nearest thing to a liveness check, and the paper does not say which restart mode it used.

So the case study stands: the ownership claim is argued, not tested, and the evaluation does not enumerate panic points. The paper's text was read through a tool that summarises the PDF; section numbers and wording should be checked against the PDF itself before submission [A]. The finding does not rest on an abstract: it rests on Section 6 and §4.2.2.

---

## 2. Research questions, hypotheses and outcome definitions

### 2.1 Research questions

| RQ | Question | Role |
|---|---|---|
| **RQ1** (method) | Does exhaustive panic-point enumeration find failure signatures that hand-placed or randomly sampled injection misses? | Headline |
| **RQ2** (correctness) | Does concurrent restart (B1c) violate safety or liveness, compared with restart-after-unwind (B1r) and no restart (B0)? | Case-study finding |

Application-level mitigation of a concurrent-restart violation is the natural follow-up. It is **future work** (Section 13), not part of this paper.


### 2.2 Outcome tuple (formal)

For a run $r$ the oracle emits the tuple

$$\Omega(r) = (S_{state}, S_{read}, S_{iso}, L_{others}, L_{repl}, D_{out}, M_{dl}, R, T)$$

| Field | Domain | Meaning |
|---|---|---|
| $S_{state}$ | bool | All invariants hold at the first checkpoint after $t_3$ and at the horizon; no mutex owner is a terminated task |
| $S_{read}$ | bool | No accepted read returned an invariant-violating value (Section 5.3) |
| $S_{iso}$ | bool | Frames from non-faulted tasks match golden byte-for-byte |
| $L_{others}$ | bool | No non-victim task blocked longer than $B$ |
| $L_{repl}$ | bool or n/a | Replacement completes one full period (n/a for B0) |
| $D_{out}$ | instructions or cycles | $t_4 - t_0$: time to the first consumer frame carrying a post-fault producer sequence number |
| $M_{dl}$ | integer | Missed deadlines of other tasks |
| $R$ | bool or n/a | $K=10$ consecutive periods match golden from some $t_R \le t_0 + W$, with $S_{state}$ true and no reset |
| $T$ | none, T0a, T0b, hang, reset | Terminal event |

**Timeline.**

- $t_0$: fault, taken from the injected trace.
- $t_1$: unwinder entry.
- $t_2$: SVC 252.
- $t_3$: final SVC 253 (unwinding finished).
- $t_4$: first correct post-fault output.

**Derived labels** (never stored as the primary result):

- *recovered-clean* $= R \wedge S_{state} \wedge S_{read} \wedge S_{iso}$
- *recovered-with-exposure* $= R \wedge \neg S_{read}$
- *safe-but-stuck* $= S_{state} \wedge S_{read} \wedge \neg(L_{others} \wedge L_{repl})$
- *unsafe-but-running* $= \neg S_{state} \wedge L_{others}$

### 2.3 Failure signature (defined before the campaign)

A signature is computed from oracle output only. It never uses the site, the point or the state class, so the method that finds failures does not also define them.

$$\text{sig}(r) = (\{\text{violated predicates}\},\ \text{first violating object.field},\ T,\ L_{others},\ L_{repl})$$

- **Equal signatures** mean equal on the five signature fields, not equal tuples. $D_{out}$ (a timing measure) and $M_{dl}$ (a count) are left out on purpose: they take many near-unique values, so including them would make almost every run a distinct "failure". They are reported per signature as distributions.
- **Distinct failures** means distinct signatures.
- A **failing point** is one run; a **signature** is a class of runs.
- The **taxonomy** is the set of signatures, each with its count of runs and sites.

### 2.4 Hypotheses

H1–H3 are confirmatory, tested with Holm–Bonferroni correction at α = 0.05. H4 is a measurement, not a test. Every other analysis is labelled exploratory.

**H1 — does Hopter's ownership claim survive exhaustive injection?** [H]

The Hopter paper's design relies on Rust ownership to rule out races between an unwinding instance and its restarted replacement. H1 is the falsifier of that claim at the points the campaign can reach, and it is the result the paper leads with.

- *Prediction:* under B1c, the number of points with an exposed accepted read on the lock-protected O1 is 0.
- *Read paths tested:* C → O1 and S′ → O1, through `o1_read_return`.
- *Falsifier:* any non-zero O1 count. One exposed read contradicts the claim at that point.
- *Reporting a zero:* with 0 exposed reads over $N$ points, report the one-sided exact 95% upper bound $1 - 0.05^{1/N}$ on the per-point exposure rate. A zero is a bounded result, not a proof of safety.
- *Positive control:* a zero is only informative if the oracle can see exposure at these read paths. That is shown by calibration (V3′) and by seeded bug 1 (V8-lite, Section 8.1), which makes the same read path expose on purpose. Without the O2 object of revision 7 there is no second, naturally unsafe object, so the positive control is now by seeding, not by workload design.

**H2 — inheritance under demotion** [H]

The blocked time of S′ on a lock held by the demoted victim splits into two parts:

$$B_{S'} = H_{res} + I_{sched}$$

- $H_{res}$, **residual hold time**: instructions during which the victim is *running* while holding the lock (its remaining critical section plus unwinding up to the guard's drop).
- $I_{sched}$, **scheduling interference**: instructions during which the victim holds the lock but is *runnable and not running*.

Both are measured from task-switch events (Section 5.4) and lock-owner values.

- *Prediction:* with inheritance (FACT-PI, one hop, contended path [E]), the hog adds no $I_{sched}$ beyond one scheduling tick. The bound is **exploratory** until the E1 dry run (P8c) measures $I_{sched}$ with the hog on and off; the bound is then frozen in the preregistration.
- *Not predicted:* $H_{res}$ is reported as a distribution, not bounded.
- *Analysis:* per point, the paired difference (hog on − hog off) in $I_{sched}$ and $H_{res}$. Full distributions, not maxima.
- *Falsifier:* $I_{sched}$ grows with the hog, meaning demotion overrides the inherited priority, or inheritance never engages because S′ does not reach the contended path.

**H3 — method power (RQ1)** [H]

Resample E1 1,000 times under each strategy: hand-placed (one site per task), random 10%, 25% and 50%, and full enumeration.

- *Prediction:* full enumeration finds at least one signature that hand-placed injection misses in every resample, and that random 25% misses in at least 5% of resamples.
- *Report:* number of signatures; sites per signature; detection rate per strategy with Wilson 95% intervals; points needed to first find each signature.
- *Power, planned and not yet computable.* The effect size depends on how many distinct signatures E1 contains, and there is no pilot for the non-prologue classes. The planning rule is fixed now: the E1 dry run counts distinct signatures $m$ and sites per signature. H3 is **confirmatory only if $m \ge 3$**, with at least one signature that appears at 10 or fewer points. The preregistration then states the resample power from those observed counts, by simulation. With $m < 3$ H3 is reported as exploratory and the method claim rests on calibration, equivalence and recall.
- *If E1 finds no failing signature at all* (H1 holds, no other failures), H3 is uninformative about power. That outcome is reported as such, and the method claim then rests on the calibration, equivalence and recall results.

**H4 — compression of the adaptive state-class abstraction** [measurement]

Section 3.3 builds the abstraction so that classes are homogeneous by construction. The question is how much it compresses and whether it predicts.

- *Report:* number of classes against number of points (compression ratio); class-size distribution; the raw σ fields that forced splits, ranked by how often they split; and **held-out prediction accuracy** (Section 3.3).
- *No pass or fail threshold.* Poor compression is itself a finding about Hopter's recovery: it means outcomes depend on state the coarse class does not capture.

---

## 3. Formal panic-point and state-class definitions

### 3.1 Sites, decision instructions and points

**Static site.**

$$s = (f, o, c)$$

- $f$: the containing function symbol.
- $o$: the offset of the diverting instruction within $f$.
- $c$: the class.

$f$ and $o$ identify the site under inlining and monomorphisation: every copy is its own site. Classes:

| Class | Definition | Decision instruction |
|---|---|---|
| P | prologue ending in `svc 255` (FACT-P01) | the `bge.n` before the `svc` |
| Pd | prologue ending in `svc 254`, in drop context (FACT-SVC254) | the `bge.n` before the `svc` |
| E | compiler guard: a conditional branch to a block that calls a panic sink | the guarding conditional branch |
| X | explicit panic: a call to `rust_begin_unwind`, `panic_fmt`, `panic_explicit` or similar | the branch that selects the panic path |
| D | any E, X or P site whose function is a drop handler | as its base class |

**Decision instruction** $\text{dec}(s)$: the instruction that runs *whether or not* the panic happens. A `bl` into a sink only executes once the panic is already taken. Triggering on it is why the pilot campaign found no reachable non-prologue points [E].

**Dynamic point.**

$$p = (s, k, n)$$

- $p$ is the $k$-th execution of $\text{dec}(s)$ inside region $R$'s window.
- $n$ is the retired-instruction count at that execution in the golden run.

### 3.2 Continuation signature

For a point $p$ in victim task $v$, let the frame chain at $p$ be $F_0$ (the site's frame) through $F_m$ (the task entry). Then

$$\kappa(p) = \big[(\text{cleanup}(F_i),\ \text{guards}(F_i))\big]_{i=0}^{m}$$

- $\text{cleanup}(F_i)$: the sequence of landing-pad drop types that the `.ARM.exidx`/`.ARM.extab` entries of $F_i$'s function would run from the pc in $F_i$.
- $\text{guards}(F_i)$: the guard objects live in $F_i$ (lock guards), identified by type and by the shared object they guard.
- Frames with an empty cleanup sequence and no guards are dropped from $\kappa$.

Two points have equal $\kappa$ when the unwinder will run the same cleanups on the same shared objects, in the same order.

### 3.3 State class: an adaptive, sound-by-construction abstraction

**Raw state.** For a point $p$ in victim task $v$, let $\sigma(p)$ be the full pre-injection state vector read from the golden or stop-matched run: task priorities, states and `is_unwinding` flags; mutex owners; TLS words +0/+4/+8; live-guard depths; the ring counters `head` and `tail`; the stacklet count; the SysTick-pending flag. Every field has a name and an address, so a split can always be explained.

**Initial partition.** The coarse key

$$\mathcal{C}_0(p) = (c,\ \kappa,\ L,\ \varphi,\ \varepsilon,\ Q)$$

| Component | Content | Source |
|---|---|---|
| $c$ | site class (not the site id) | scanner |
| $\kappa$ | continuation signature (Section 3.2) | exidx and golden frame walk |
| $L: M \to \{\text{free}, v, \text{other}\}$ | lock ownership | `GenericMutex.owner` @+4 [E] FACT-OFF |
| $\varphi$ | run, drop(d), unwinding, or pending | `Task.is_unwinding` @175 [E]; TLS `nested_drop_cnt` and `unwind_pending` [E] FACT-TLS |
| $\varepsilon$ | per object: live-guard depth and ring-count class (empty, middle, full) | object values [D] |
| $Q$ | runnable tasks with effective priority ≥ $v$'s, plus whether a SysTick is pending | `Task.priority` and `state` [E] FACT-OFF |

`site_id` stays on the record for reporting only. Distinct sites can share a class.

**Refinement.** E1 injects every point, so every point has an outcome tuple $\Omega(p)$ and a failure signature. Refinement then runs on the completed campaign:

1. Group points by $\mathcal{C}_0$.
2. For each group whose members do not all share one signature, find the raw σ field that best separates the signatures (greatest information gain, ties broken by a fixed field order) and split on it.
3. Repeat until every group is signature-homogeneous.

The result is a partition that is homogeneous on the whole campaign **by construction**. On its own that is trivial, because singleton classes are always homogeneous. The non-trivial results are therefore the two measurements below.

**What is measured, and what is claimed** [H]:

- **Compression:** the number of final classes against the number of points, and the list of σ fields that forced splits. A field that forces many splits is a missing dimension of the abstraction, named and ranked.
- **Prediction:** build the partition on a random half of the points, then predict the signature of each held-out point from its class (a held-out point whose raw σ matches no class is reported as unpredicted). Report accuracy with a Wilson 95% interval, repeated over 100 random splits. High accuracy with strong compression is what would justify using one representative per class in a later, larger campaign. It is not what this paper uses to skip any point.

**Preregistered interpretation, not a gate.** The result is read as "interesting" if held-out accuracy is at least 80% (lower Wilson bound) while the classes number at most 20% of the points. Anything else is reported as a descriptive finding about how much of Hopter's recovery depends on fine-grained state. Both outcomes are publishable; the threshold only fixes the wording before the data exists.

**What the abstraction does not claim.** Soundness holds for the executed campaign. For unexecuted points it is a prediction, and the held-out accuracy is its only evidence. The conditional assumptions behind the coarse key are [A]:

- (i) the scheduler is deterministic given $Q$ and the tick phase;
- (ii) every predicate reads only objects whose consistency is determined by $\varepsilon$;
- (iii) the points share a workload period phase.

Where they fail, the raw σ field that exposes the failure is exactly what refinement reports.

### 3.4 Lemma 1: decision-instruction enumeration

**Setting.** Work on the compiled instruction-level CFG of the ELF. A *sink entry* is a CFG edge into a block that calls a panic sink or ends in a prologue `svc 255` or `svc 254`. Indirect branch and call targets are resolved from golden traces where observed and otherwise listed as unresolved (Section 7.1, item 5).

**Definition.** A *site* is a sink-entry edge $e$. Its decision instruction $\text{dec}(e)$ is the conditional branch whose outcome selects $e$, together with the direction taken. If $e$'s source block ends in an unconditional branch, $\text{dec}(e)$ is the nearest conditional branch on the unique path into that block. If paths merge before the sink block, each entering edge is its own site.

**Lemma 1.** For a binary whose indirect targets are all resolved, every dynamic execution that reaches a panic sink entry executes $\text{dec}(e)$ in the direction of $e$ for exactly one site $e$ immediately before it, and distinct sites have distinct (instruction, direction) pairs.

*Proof sketch.* A dynamic execution is a path in the CFG. The path enters a sink block through exactly one edge $e$, so it determines one site. By the definition of $\text{dec}$, the path reaches $e$ through that branch's chosen direction, so the decision instruction is executed with that outcome. Two different sink-entry edges differ in source instruction, in direction, or both, so their pairs differ. ∎

**What follows.** Enumerating the sink-entry edges of the resolved CFG enumerates every panic point the binary can take, so site coverage is **exhaustive for the resolved CFG**. Dynamic points are the executions of $\text{dec}(e)$ in the golden run.

**Caveats, each bounded:**

1. **Unresolved indirect transfers.** The lemma covers resolved targets only. Unresolved ones are listed, and their count is reported next to every inventory.
2. **Duplicated or folded guards.** The compiler may duplicate one source-level check into several edges (more sites per source check, none missed) or fold a check into an earlier compare (the sink edge's decision instruction then also decides other behaviour). Both change counts, not coverage. Section 7.3 measures how counts change under compiler settings.
3. **Predicated execution in Thumb-2.** A conditional call inside an `it` block has its decision in the `it` condition, not in a branch. The scanner treats the `it` instruction as the decision instruction in that case [A], checked on the benchmark crate (Section 7.2).
4. **Multi-predecessor source blocks.** If the source block of $e$ has several predecessors, no unique guarding branch exists. $\text{dec}(e)$ is then the **set** of guarding branches of its predecessors, the site is split into one site per predecessor edge, and the count of such blocks is reported next to the inventory.
5. **Source-level claims.** The lemma is about the binary. A statement about source-level panics needs the compiler mapping and is not made.

---
## 4. F10 workload (`f10m`)

`f10m` is a new binary. `firmware/src/main.rs` stays byte-identical, so the existing V1–V5 baselines stay valid [E].

### 4.1 O1 — lock-protected SPSC ring

```rust
struct Ring { head: u32, tail: u32, slots: [Rec; 16] }   // inside hopter::sync::Mutex
struct Rec  { seq: u32, payload: [u32; 4], crc: u32 }
```

- `head` and `tail` are **free-running `u32` counters**. The slot index is `i & 15`. `count = tail.wrapping_sub(head)`, in `u32` arithmetic.

**Invariants:**

1. `tail.wrapping_sub(head) <= 16`. The producer refuses to push at 16.
2. Every live slot, `i in head..tail` using wrapping iteration, has a valid crc.
3. Live slots carry consecutive `seq` values.

This tells empty (0) apart from full (16) and gives defined wraparound.

- **Writer**, under the lock: write the slot, write its crc, then `tail = tail.wrapping_add(1)`.
- **Reader**, under the lock: read slot `head & 15` **into a local copy-out buffer**, check the crc, then `head = head.wrapping_add(1)`, and return through `o1_read_return`. The copy-out buffer has a known stack address at the marker, which Section 5.1 uses to read exactly the values the reader accepted.

### 4.2 Tasks and schedule

In Hopter a smaller number means higher priority (FACT-TB [E]).

| Task | Priority | Role |
|---|---|---|
| main | 0 | spawns tasks, ends the run |
| S (producer) | 4 | updates O1; restart mode per config; `deep` places the update six frames down |
| C (consumer) | 5 | reads O1 each period; emits frame `(seq, digest(O1), crc)` |
| M (hog, `hog`) | 7 | CPU-bound; never touches O1 |

**Schedule check.** The intended orderings are checked against the **Pass-2 trace** (the marker-schedule execution, which is the one the verdicts describe) and the stop-matched control, not against the unstopped golden, as part of the V1 and V5 rerun on `f10m` (not a separate gate):

- per B1c point, `S′ entry < t3`, so overlap really occurs;
- `t3 − t1` is longer with the hog on than off;
- `C` runs between `S′ entry` and `t3` at least once per overlap window.

### 4.3 Configurations

| Config | Spawn |
|---|---|
| B0 | `spawn` |
| B1r | `spawn_restartable_no_concur` [E] FACT-B1R |
| B1c | `spawn_restartable` [E] FACT-B1R |

E1 therefore runs 3 configs × {hog off, on} × {shallow, deep}. The `B2c` build target and the O2 object are removed from `f10m`; the Makefile `elfs` loop drops `B2c` when `f10m` lands.

---

## 5. Oracle specification and calibration

The oracle is treated as a contribution in its own right, with its own spec and calibration report.

### 5.1 Value access by two-pass deterministic replay (ADR-004, revised)

**Why.** The oracle needs object values, but QEMU 6.2's plugin API has no value access (FACT-QEMU [E]). `qemu_plugin_mem_get_value` exists in the QEMU v9.2.0 header (commit `ae35f03`, API version 4; FACT-QEMU92H [E]), and a minimal plugin compiles against it (`plugins/valprobe`, `pilot/P07`). What is **unverified** is its run-time behaviour on Cortex-M4 for every access width and for `ldrex`/`strex` (FACT-QEMUVAL), because this host has no 9.2.0 binary. Moving from the pinned 6.2.0 to 9.2.0 would also change the platform that the pilot, the FACT-RSP numbers and ADR-003 were measured on. Making E1 depend on that move puts the whole campaign behind one gate. QEMU is deterministic under `-icount shift=0,align=off,sleep=off` (ADR-003 [E]), which removes the need.

**Design** [D]:

- **Pass 1: inject and trace.** The existing memtrace plugin (v1) logs addresses, sizes, pcs and kinds with the instruction counter. The run records the PC hit count and the icount of every marker (`o1_read_entry`, `o1_read_return`, `t3`, the horizon).
- **Pass 2: replay and read.** A fresh run with the same inputs and the same injection. Markers are located **by breakpoint on the marker PC**, never by Pass-1 icount. At each marker hit the *only* GDB action is a memory read of the watched ranges: the reader's copy-out buffer at `o1_read_return`, and the O1 object at the checkpoints after `t3` and at the horizon. Then resume.

**What the marker read returns.** At `o1_read_return` the copy-out buffer holds exactly the values the reader loaded and is about to return, which is the quantity the read verdict needs (Section 5.3). A torn read that was repaired before the marker is therefore still caught, because the buffer was filled during the read.

**Open risk, stated plainly** [A]. Each stop shifts the SysTick phase by about 188 instructions (FACT-RSP [E], an approximate measurement). Pass 2 adds one stop per marker that Pass 1 did not have, so after the first marker every later event in Pass 2 sits at a shifted icount. Icount arithmetic from Pass 1 is therefore **not used to find markers**: the shift is measured as approximate, and nothing shows it is exactly constant per stop. The design is:

1. **PC breakpoints locate markers.** Given a fixed stop schedule the run is deterministic, so the k-th hit of a marker PC is the same dynamic event on every repetition of that schedule. Pass 1 icounts are **not** used as a bound. A first version bounded each hit by $188 \times (\text{stops so far}) + \epsilon$; V3′ showed that no such bound exists, because every stop also advances the kernel tick by one (FACT-TICKSTOP), so the Pass-2 shift is not a function of the stop count (ADR-004, Amendment 1). Validity is decided by the integrity rule below, and the shift is only measured and reported.
2. **Identical stop schedule.** Every run in a comparison, including its stop-matched control, uses the same marker-stop schedule, so verdicts are judged against runs perturbed in the same way.
3. **Determinism-under-stops check (V3′).** For each calibration case, run once without marker stops and once with them. The two must agree on every predicate that does not depend on a marker value: $S_{state}$, $S_{iso}$, $L_{others}$, $L_{repl}$, $R$ and $T$. **This check does not cover $S_{read}$**, which needs marker-time values and so cannot be produced by a no-marker run. The validity of the read verdict rests entirely on the V3′ calibration cases (torn-word windows, state-only control, double reader).

**Is the shift constant or data-dependent?** Neither a constant nor a function of the stop count [E, FACT-TICKSTOP]. FACT-RSP records about 188 instructions per stop, which is the footprint of the SysTick handler that runs on resume; each stop also advances the kernel tick by 1, so tick-based sleeps expire early in Pass 2 and the shift grows by thousands of instructions per consumer period. V3′ measures the residual $(\text{icount}_2 - \text{icount}_1) - 188 \times \text{stops}$ per marker kind and reports its spread; it is information, not a validity rule. Calibration windows are counted in consumer progress, not ticks, for the same reason.

**Expected data loss, preregistered.** Cases that become `oracle-invalid` under the integrity rule are lost. The preregistration states the acceptable rate before E1: at most 5% of points per cell. The V3′ report gives the observed rate on the calibration grid, and the E1 dry run gives it on real points. If the dry run exceeds 5%, E1 does not start until the marker schedule is changed. Invalid runs are always counted and reported; they are never silently dropped.

**Integrity rule** (amended by ADR-004 Amendment 1). A run is **`oracle-invalid`**, never a recovery failure, when: (a) a marker PC is not hit the expected number of times (`marker-count`); (b) the markers are hit in a different order in Pass 2 than in Pass 1 (`marker-order`); (c) a second Pass 2 with identical inputs gives a different marker trace (`non-repeatable`); (d) the determinism check fails for a marker-independent predicate, $S_{state}$, $S_{iso}$, $L_{others}$, $L_{repl}$, $R$ or $T$ (`determinism`); or (e) an access falls in the SRAM bit-band alias (`bitband-access`, FACT-BITBAND). There is no icount rejection rule.

**Optimisation, not a gate.** The value-trace route remains available as a speed-up. If used, ADR-004b freezes only after: (1) pin the exact QEMU release and commit (done, v9.2.0); (2) grep the pinned `qemu-plugin.h` for `qemu_plugin_mem_get_value` and record its sha256 (done, FACT-QEMU92H); (3) compile a minimal plugin against it (done, `plugins/valprobe`); (4) obtain values for 1-, 2-, 4- and 8-byte accesses; (5) match logged values against known constants from the calibration firmware. Steps 4 and 5 need a 9.2.0 binary, and the pilot's determinism, SysTick-shift and instruction-count facts must be re-measured on 9.2.0 before any result from it is compared with the 6.2.0 pilot. If any step fails, the backport branch is started that week; E1 does not wait for it. If used, the extra calibration cases CAL-STREX (a failed `strex` logs no store) and CAL-ORDER (observed callback order of `ldm`, `stm`, `push`, `pop`, `ldrd`, `strd`) become mandatory. GDB watchpoints stay rejected (FACT-RSP).

### 5.2 Watched ranges and bit-band aliases

- **Scope:** the O1 object range and the reader's copy-out buffer from the spec. Stack traffic outside those ranges is not read.
- **Bit-banding.** The Cortex-M4 SRAM bit-band alias is `0x22000000–0x23FFFFFF`. The firmware does not use it [A]. `netduinoplus2` instantiates `TYPE_STM32F405_SOC`, and the STM32F405 SoC sets `enable-bitband` on its ARMv7-M core in QEMU 6.2.0 [E] FACT-BITBAND, so aliases are live in this machine. Any logged access in the alias range therefore marks the run `oracle-invalid`.

### 5.3 Read verdict

**Exposure is judged at the point of consumption.** For an application read path with return marker $\rho$ (`o1_read_return`), let:

- $V$ be the copy-out buffer contents read at $\rho$ (Section 5.1);
- $\text{Inv}_o$ be evaluated over $V$, with the ring counters read at the same marker.

The read is **exposed** if it was *accepted* (returned to application code) and $\text{Inv}_o(V)$ is false. A read the reader itself rejected on a crc mismatch is not exposed.

### 5.4 Event ordering and task attribution

- **Order:** the plugin's global event sequence number `seq` is primary; instruction count is secondary, for timing.
- **Task attribution:**
  - events in the **dynamic extent of an exception** (from the exception's entry, the first instruction of the PendSV, SVCall or SysTick handler, to its return, `bx lr` or `pop {.., pc}` of that handler, including any exception nested inside) are attributed to the **kernel**;
  - every other event belongs to the task named by the most recent store to `CUR_TASK_CTXT_PTR` (value − 16 = `Task`, FACT-OFF).
- **Why not symbol ranges.** The store to `CUR_TASK_CTXT_PTR` is executed by `update_cur_task`, called from `pendsv_handler`, called from `PendSV`; neither callee lies in the three handler symbols, so a pc-range rule leaves 51 non-kernel events between each store and the return (FACT-CTXSTORE). The extent rule needs no symbol list.
- **Calibration case CAL-SWITCH** checks that this store marks the boundary: every steady-state store lies inside exactly one balanced PendSV entry-to-return extent. Under the extent rule "no non-kernel events between the store and the return" holds by definition, so it is not the test. The first event after the return is reported by function. The trace holds no stored values, so that the new task's code runs first is **not** verified. V3′ logs PendSV extents only; SVCall and SysTick extents are not checked.

### 5.5 Calibration protocol (gate V3′)

Firmware feature `calib` adds a calibration task. It stores a torn single word into a chosen field, holds it for $w$ instructions, then repairs it. The window $[t_{corrupt}, t_{repair}]$ comes from `SITE` events at `calib_corrupt` and `calib_repair`.

| Factor | Levels |
|---|---|
| Field | O1 `tail`; O1 slot `seq`, payload word, `crc` |
| Width | 1, 2, 4 bytes |
| Window | shorter than one consumer period; longer than one period |
| Reader | consumer; replacement; **none** (state-only control); **double reader** (once inside the window, once after repair) |
| Special | CAL-SWITCH; determinism-under-stops (Section 5.1) |

**Pass criteria** (hard gate):

- Every accepted read inside a window is flagged.
- Zero flags outside windows.
- Zero flags over 1,000 golden runs per configuration.
- **State-only control:** zero read violations (the state violation may be logged).
- **Double reader, `tail` cells:** exactly 1 violation and 1 valid read. A torn `tail` is the only field whose torn read the reader can accept: the reader's crc covers `seq` and payload.
- **Double reader, slot cells (`seq`, payload, `crc`):** the reader's crc rejects the torn word, so there are 0 accepted reads in the window and 0 exposures ($S_{read}$ holds), the read after the repair is valid, and $S_{state}$ sees the corruption at a checkpoint inside the window.
- **Invalid rate:** at most 5% of calibration cells `oracle-invalid` under the integrity rule of Section 5.1.
- CAL-SWITCH (extent rule, Section 5.4) and determinism-under-stops pass as above.

**Why the calibration is representative of real torn reads.** A reviewer can ask whether synthetic torn words say anything about torn reads at `o1_read_return`. Three arguments, in decreasing strength:

1. **Same path.** The calibration consumer and replacement use the production read function and the same marker, so the copy-out buffer, the marker PC and the verdict code are exercised unchanged. Only the source of the inconsistency differs.
2. **A natural torn read exists in the workload.** Seeded bug 1 (Section 8.1) makes the real guard drop the mutex before rolling back `tail`, so the torn state comes from the real unwind path and not from a calibration store. Bug 1 is flagged by the same marker read. The calibration grid shows the oracle sees every torn word it is given; bug 1 shows the oracle sees one produced by Hopter's own unwinding.
3. **The grid covers the field space of O1.** Fields are `tail` and every word class of a slot (`seq`, payload, `crc`); widths are 1, 2 and 4 bytes; windows are shorter and longer than a period. Those are all the ways a value in O1 can be partly written on this target, which has no 64-bit stores to O1.

What remains unclosed: a torn read whose inconsistency spans two objects is not covered, because O1 is the only object. That limit is stated, not argued away.

The report gives the **number of reads tested per cell**, not just runs. An out-of-band debugger write is not detectable by this design, since no shadow memory compares it. That is a stated limitation. The injector's own writes (TLS `unwind_pending`) are recorded in the run manifest.

---

## 6. Injection-equivalence methodology (gate V2′)

### 6.1 Equivalence record

Each class gets one record with the same structure:

| Field | Content |
|---|---|
| Boundary | `UnwindInitContext` at `bl create_unwind_state` (unwind.rs:830-863 [E] FACT-NATP), then the landing-pad sequence |
| Compared fields | (1) r4–r11, d8–d15; (2) SP and LR as captured (r1, r0 of the context); (3) `Task` state, priority, `is_unwinding`; (4) TLS words +0/+4/+8; (5) mutex owners and live guards; (6) the full `UnwindInitContext`; (7) landing-pad sequence (SVC 253 pcs, in order); (8) outcome tuple $\Omega$ |
| Allowed differences | each listed with its justification |
| Sites tested | at least 30 for P and X, at least 50 for Pd and E, or all if fewer |
| Result | pass or fail, with a mismatch triage (benign, injector bug, semantic gap) |

**Acceptance requires equality of fields 1–7 at the boundary.** Matching outcomes (field 8) are necessary but never sufficient, because different initial states can converge.

### 6.2 Per-class triggers and allowed differences

| Class | Natural trigger | Injection | Allowed differences (justification) |
|---|---|---|---|
| P | `natural-p`: `set_stack_limit(L)` (builder.rs:63 [E]), with L measured so that call k overflows | PC := `start_unwind_entry` at the `bge` | `STACK_EXTEND_COUNT` +1 on the natural path (`more_stack` increments it, segmented_stack.rs:263 [E]); r3 compared relative to the allocator base (heap address) |
| Pd | overflow inside a drop handler | write TLS `unwind_pending = 1` (0x20000008, FACT-TLS [E]) and let the drop epilogue call `deferred_unwind` | none expected: the natural deferred path is reused |
| X | `PPE_PANIC_REQ` → `bl rust_begin_unwind` (0x0800188e in B0 [E]) | stop at the decision branch; PC := `start_unwind_entry`, LR := the return address of the sink call | frames of the panic runtime (handler, `panic_fmt`) are absent on the injected path. Allowed only because their exidx cleanup sequence is empty, which is checked per build. Boundary moves to the first landing pad |
| E | `natural-e`: out-of-range index from a test static | at the decision branch, PC := sink block, with operands set to the failing comparison | as X |
| D | E, X or P inside a drop handler | as the base class; Pd rules apply when `nested_drop_cnt > 0` | as the base class |

### 6.3 Confidence bound

With 0 mismatches in $n = 30$, the **one-sided exact (Clopper–Pearson) 95% upper bound** on the mismatch rate is

$$1 - 0.05^{1/30} = 9.5\%$$

(the rule of three gives about 10%). For comparison, a two-sided Wilson 95% interval gives an upper bound of $z^2/(n+z^2) = 11.4\%$. The proposal reports the **one-sided exact** bound.

**Per-class sample sizes.** P and X have natural triggers, but Pd and E are the classes where the equivalence record is the main evidence, so they get more: **at least 50 pairs each (bound 5.8%), or all sites if fewer**, and the harness is automated so this costs compute only. Results are **reported per class**, never pooled, each with its own bound. The structural argument is stated separately and is weaker evidence than the sample: Pd reuses the natural deferred path (write `unwind_pending`, let `deferred_unwind` run), so a mismatch there would mean the injector wrote the wrong TLS word, which is checked directly in field 4 of the record.

---

## 7. Scanner methodology and coverage metrics

### 7.1 Fixes

1. Match `svc 254` (Pd).
2. Add `rust_begin_unwind`, `rust_panic*`, `panic_explicit` and `panic_fmt` to the sinks.
3. Decode `b.w` tail calls into sinks.
4. Emit $\text{dec}(s)$ for every E and X site.
5. Record indirect `blx rN` targets from golden traces, and list the unresolved ones.

### 7.2 Ground truth

- **Annotated benchmark crate** `firmware/bench/`: functions with known inventories, including:
  - a bounds check;
  - an `unwrap`;
  - an explicit `panic!`;
  - a drop handler with a nested call;
  - a generic monomorphised twice;
  - an `#[inline(always)]` callee folded into two callers;
  - a tail-call panic;
  - a conditional call inside a Thumb-2 `it` block (Lemma 1, caveat 3).
- **Same-compilation assembly:** build with `--emit=asm,link` and count prologue SVCs and panic calls in the assembly.

### 7.3 Compiler variation: the one generalization axis

For the first paper the generalization claim is **across compiler settings**, not across runtimes or workloads. Reason: the scanner and campaign already exist, so the cost is a rebuild and a rerun, and it supports a claim runtime sampling cannot make: that the method tracks how the compiler transforms panic behaviour.

- **Settings:** at least `opt-level=3` against `opt-level="s"`, and LTO on against off, on the benchmark crate and on `f10m`.
- **Report per setting:** site inventory by class; unresolved indirect transfers; recall and precision (Section 7.4); E1 signature set and its overlap across settings; whether each H1–H3 verdict is unchanged.
- **Site identity** $(f, o, c)$ is per copy, so inlining and monomorphisation change counts but not definitions (Lemma 1, caveat 2).

**Why this axis.** Compiler settings change how many panic edges exist and where their decision instructions sit, so varying them tests Lemma 1's robustness directly: the lemma says enumeration is exhaustive for whatever CFG the compiler produced, and a changed inventory under a changed compiler is the case that would expose a scanner tied to one code shape. A second RTOS or second workload would test generality of the findings, which costs months and is out of scope for this paper (Section 13).


### 7.4 Metrics, kept separate

| Metric | Definition | Establishes |
|---|---|---|
| Static precision | $\lvert F \cap G \rvert / \lvert F \rvert$ | how many reported sites are genuine |
| Static recall | $\lvert F \cap G \rvert / \lvert G \rvert$ | how many known sites are found |
| Dynamic reachability | reached $\text{dec}(s)$ in R ÷ static sites in R | what the workload exercises |
| Dynamic trigger coverage | successfully triggered points ÷ reached points | what the injector can drive |

**Gate R:** recall 1.0 for P, Pd and X, and ≥ 0.95 for E, on the benchmark; every miss explained. The claim is scoped to **this benchmark and toolchain**, not to arbitrary Rust binaries.

---

## 8. Experimental design, statistics and negative controls

| Item | Specification |
|---|---|
| Determinism | QEMU runs are deterministic (ADR-003 [E]). Counts are exact; there are no repetitions or intervals on QEMU counts |
| Comparability | for $k > 1$ stops, a **stop-matched control** (same breakpoint and marker schedule, no diversion) replaces golden as the reference. $t_0$ is taken from the injected trace (FACT-RSP item 5 [E]) |
| E1 | all points × 3 configs × {hog off, on} × {shallow, deep} on `f10m` |
| H1 | any exposed O1 read under B1c is a falsifier; zero is reported with the one-sided exact upper bound; B1c against B1r by exact paired sign test per point set |
| H2 | paired per-point differences in $I_{sched}$ and $H_{res}$; full distributions; Wilcoxon signed-rank as exploratory |
| H3 | 1,000 resamples per strategy; Wilson 95% intervals on miss rates |
| H4 | compression ratio, split-field ranking, held-out prediction accuracy over 100 random splits (Section 3.3) |
| Multiplicity | Holm–Bonferroni across H1–H3 at α = 0.05; H4 and everything else exploratory |
| V6 (hardware, outside paper 1) | unit = the outcome bit-vector per point; 50 stratified points on STM32F412. Per-predicate agreement proportions with Wilson 95% intervals, and Cohen's κ with a 10,000-resample percentile bootstrap interval, stratified by cell. The agreement threshold is set from the run-to-run jitter measured in the V6 calibration runs and then frozen before the V6 record run |
| Reproducibility | the orchestrator refuses a tree with uncommitted changes. The pilot and E1 datasets are release artifacts with their sha256 in the manifest. Preregistration and the freeze tag come before the E1 record run |

### 8.1 Seeded bugs (V8-lite)

The seeded bug on the critical path is bug 1. It is the positive control for H1, since it makes the H1 read path expose on purpose. Bugs 3 and 4 are designed and deferred (Section 13).

| # | Bug | Expected predicate | Independent evidence | Negative controls | Status |
|---|---|---|---|---|---|
| 1 | O1 guard drops the mutex before rolling back `tail` | $S_{read}$ | marker read of the copy-out buffer at `o1_read_return` | unseeded build at the same points; seeded build with no fault | paper 1 |
| 3 | Critical-section nesting counter decremented only on normal exit | $L_{others}$ | task-switch and progress events | same | deferred |
| 4 | S caches `tail` in a static that survives restart | $S_{state}$ | final snapshot and frame sequence numbers | same | deferred |

**Pass for paper 1:** bug 1 is flagged at ≥ 1 point by $S_{read}$, and no negative control is flagged.

---

## 9. Validation gates and parallel workstreams

Revision 7 had a ten-node serial chain. Revision 8 has three workstreams that run in parallel and join at `f10m`.

```mermaid
flowchart LR
  subgraph A[Workstream A: oracle]
    A1[ADR-004 two-pass replay] --> V3p[V3' calibration incl. determinism-under-stops]
  end
  subgraph B[Workstream B: scanner]
    B1[five scanner fixes] --> R[Gate R recall on benchmark crate]
  end
  subgraph C[Workstream C: equivalence]
    C1[V2' P and X] --> C2[V2' Pd and E]
  end
  R --> C2
  V3p --> J[f10m: V1, V5, schedule check]
  C1 --> J
  C2 --> J
  J --> V7[V7 abstraction measurements]
  V7 --> V8[V8-lite bug 1]
  V8 --> PRE[Preregistration and freeze tag]
  PRE --> E1[E1 record campaign]
  E1 --> V6[V6 hardware, outside paper 1]
```

- **V2′(P, X) runs concurrently with gate R.** It needs the existing P and X triggers, not the scanner fixes, and it accepts on fields 1–7 of the equivalence record, which do not need the oracle.
- **V2′(Pd, E) waits for R**, because those classes need the `svc 254` and decision-branch fixes.
- **V-ORD and the Loom model are removed** along with O2. The schedule check is folded into the V1 and V5 rerun on `f10m`.
- **Gate numbering.** The campaign-mechanics gate that the repo calls V7 is renamed **V9**. V7 now means the abstraction measurements (Section 3.3).

**Campaign cost.** Two-pass replay costs at least twice the runs of a one-pass value trace: every injected run needs a Pass 2, and every stop-matched control is run under the same marker schedule. E1 compute is budgeted on that basis, and the paper reports the factor as the price of removing the QEMU-upgrade dependency.

No E1 record run starts until every gate on its left has passed.

| Phase | Work | Exit gates |
|---|---|---|
| **P8a** | ADR-004 two-pass replay, calibration firmware, V3′, P and X equivalence | V3′, V2′(P, X) |
| **P8b** | five scanner fixes, benchmark crate, compiler variation, decision-point triggers, Pd and E equivalence | R, V2′(Pd, E) |
| **P8c** | `f10m` (O1 only), stop-matched controls, V1 and V5 rerun with schedule check on the Pass-2 trace, E1 dry run (also measures the H2 inheritance bound) | V1, V5, V7 |
| **P8d** | V8-lite, triage, H1–H3 statistics, preregistration, freeze, E1 record run | V8-lite, prereg hash |
| **P9** | STM32F412 spot-check (outside paper 1) | V6 |

### 9.1 Publication units

Each phase should stand alone, so that a slip in a later phase does not strand the earlier work.

| Unit | Contents | Needs |
|---|---|---|
| Tools and benchmark | scanner, benchmark crate, gate R, compiler variation, Lemma 1 | P8b |
| Methodology note | equivalence records for P, Pd, X, E; the three measurement findings of Section 1.3 | P8a, P8b |
| Oracle artifact | two-pass replay, calibration report, determinism-under-stops | P8a |
| **Main paper** | E1 on F10; H1–H3; H4 measurement | all of the above, P8c, P8d |

The **equivalence study ships as its own artifact**. It does not need `f10m`, because the F10 workload that exists already exercises both P and X. It front-loads the highest-risk validity question, whether injection equals natural failure, and it stands as a result even if E1 slips.

**Minimum evidence for the first paper:** gate R passed → V2′(P, X) and V2′(Pd, E) passed → V3′ passed → E1 executed on F10 (3 configs × hog × depth × all reachable points) with preregistration and freeze tag → H1–H3 reported, H4 measured. V6, the board target and the deferred items of Section 13 stay out.

---

## 10. Threats to validity

| Type | Threat | Handling |
|---|---|---|
| Construct | "Exposure" measured at a return marker may not match application harm | Read path named in H1; S-isolation and frames as a second view |
| Construct | Failure signatures too coarse or too fine | Signature fixed before E1; taxonomy reported with counts |
| Internal | Injected panic differs from a natural one | Field-level equivalence records (Section 6); unaccepted classes excluded from headline claims |
| Internal | Marker stops alter the run being judged | Identical stop schedule for every comparison; determinism-under-stops check in V3′; `oracle-invalid` on failure |
| Internal | Breakpoint stops shift the schedule | Stop-matched controls; $t_0$ from the injected trace |
| Internal | Harness bugs mistaken for Hopter bugs | T0a reruns, V4 and V5, capped cluster triage |
| External | One RTOS, one workload, one MCU, one toolchain | Stated; applicability conditions A1–A5; the compiler is the only varied axis (Section 7.3) |
| External | QEMU differs from hardware | Paper 1 is framed as an **emulation-validated method**: no timing claim comes from QEMU, outcome claims are about control flow and state, and hardware agreement (V6, 50 stratified points) is stated as future work and as a limitation of the abstract-level claim "MCU applications" |
| External | Scanner recall measured on one benchmark | Claim scoped to benchmark and toolchain |
| External | **Overlap with Hopter's own evaluation** | Section 1.4: its evaluation uses a few hand-picked faults and does not test concurrent-restart safety; wording to be confirmed against the PDF |
| Conclusion | Multiple hypotheses | Holm–Bonferroni across H1–H3 |
| Conclusion | A zero H1 count read as proof of safety | Reported with the one-sided exact upper bound; positive control by calibration and seeded bug 1 |
| Conclusion | Abstraction trivially homogeneous | Compression and held-out prediction reported, no pass or fail claim (Section 3.3) |

---

## 11. Claim register

| Claim | Label |
|---|---|
| Hopter pinned at v0.3.1, `6d8b6f6` | [E] FACT-000 |
| Opt-out API is `spawn_restartable_no_concur` | [E] FACT-B1R |
| One-hop priority inheritance on the contended path | [E] FACT-PI |
| 72 `svc 255` + 27 `svc 254` prologues, plus 4 non-prologue TLS uses = 103 instructions | [E] FACT-SVC254, `pilot/P06` |
| Drop-context overflow defers the panic | [E] FACT-SVC254, FACT-TLS |
| Natural P path ends in `start_unwind_entry` with lr and sp captured | [E] FACT-NATP |
| Breakpoint stops shift SysTick by about 188 instructions | [E] FACT-RSP |
| `netduinoplus2` uses the STM32F405 SoC, which enables bit-banding in QEMU 6.2.0 | [E] FACT-BITBAND |
| 128 runs completed, prologue injection only | [E] `data/manifest.json`, pilot evidence |
| QEMU is deterministic under the ADR-003 flags | [E] ADR-003 |
| Marker stops in Pass 2 do not change marker-independent predicates | [A], tested by determinism-under-stops; the read verdict rests on V3′ calibration |
| QEMU v9.2.0 plugin header declares `qemu_plugin_mem_get_value`; a probe plugin compiles | [E] FACT-QEMU92H |
| The API returns correct values at run time for all widths and `strex` | [A] FACT-QEMUVAL, unverified; optimisation only |
| Firmware does not use bit-band aliases | [A], checked by `oracle-invalid` rule |
| Lemma 1: enumeration is exhaustive for the resolved CFG | [D] proof sketch; scanner recall is tested by gate R |
| Abstraction predicts held-out outcomes | [H] H4, measurement |
| Ownership prevents exposure on O1 | [H] H1 |
| Inheritance bounds $I_{sched}$ under the hog | [H] H2, threshold exploratory |
| Enumeration beats sampling | [H] H3 |
| Oracle, injector, scanner, `f10m` | [D] |
| The combination is novel | [H]; abstract-level review of eight sources, verification debt listed in Section 12 |

---
## 12. Prior-art comparison and references

**Review depth.** Six of the eight sources below were read at **abstract, project-page or README level**. The Hopter evaluation (Section 1.4) and the FATE/DESTINI paper were read in more depth, through a tool that summarises the full text. The findings use only what those pages state. Full-text reading is still owed for the items in the verification-debt list. The novelty claim in Section 1.1 is worded as a claim, and it stays exposed to those readings.

| Source | What it does [E, from the source page] | What it cannot do against A1–A5 | How PANORAMA differs |
|---|---|---|---|
| **LFI** (Marinescu and Candea, DSN 2009; USENIX ATC 2010) | Library fault injector. Profiles the errors a shared library exposes by static analysis of binaries, and injects error return codes and side effects at the boundary between libraries and applications. Reported 11 new bugs and a 35%–60% improvement in recovery-code coverage | Injects only where a library call can return an error. A compiler-generated panic inside the program, such as a stack-overflow prologue or a bounds check, is not a library return. No state-level oracle for an in-process unwinder (A1, A4) | Injection points are the decision instructions of panic edges in the binary itself, not library call sites |
| **fail-rs** (TiKV) | Fail points: code instrumentations the developer places with a macro, compiled in only with the `failpoints` feature, controlled by name | Needs source annotation at developer-chosen places. Compiler-inserted checks have no annotation (A1). Tests share global state and must be serialised | Discovery from the ELF, with no source change; every compiler-generated panic edge is a candidate |
| **FATE and DESTINI** (Gunawi et al., NSDI 2011) | Full text read. Failure IDs pair an I/O point (static call and source, dynamic stack trace, domain context) with a failure type (§4.1). Default exploration is brute force over all observed failure IDs, up to three failures per run (§4.2.2). Pruning clusters failures by recovery behaviour observed in single-failure runs and keeps one representative per cluster (§4.3.1), and uses node symmetry (§4.3.2). The paper says the strategies are not sound (§4.4). DESTINI checks recovery with declarative specifications. Over 40,000 failure scenarios, 74 specifications, 16 new bugs | Failure points are I/O events in distributed systems, not in-process control-flow diversions. The paper does not say it checks that an emulated failure matches a natural one (failures are emulated as Java I/O exceptions and crashes, §6) (A5) | Closest prior art, and for Section 3.3 the overlap is real: clustering by observed recovery behaviour with one representative per cluster is the same compression idea. **Differences:** (1) FATE's clustering is by follow-on failure IDs, ours by the oracle's outcome signature; (2) FATE's pruning is admitted unsound, ours is homogeneous on the executed campaign by construction; (3) ours names the raw-state field that forced each split, so a disagreement is explained; (4) ours is scored by held-out prediction. These are refinements of a known idea, not a new idea, and the paper says so |
| **ALICE** (Pillai et al., OSDI 2014) | Analyses application update protocols and finds crash vulnerabilities: update code that needs particular persistence properties. 60 vulnerabilities in 11 systems | File-system crash states built for a persistence-property model, not injection into running recovery code (A3, A5) | Different failure domain. Shares the idea of exploring states the program may be left in; PANORAMA injects at execution points and judges recovery of live task state |
| **CrashMonkey and ACE** (Mohan et al., OSDI 2018) | Bounded black-box crash testing. ACE generates workloads exhaustively inside a bound; CrashMonkey records and replays, simulates power-loss crashes and checks recovery. Found 24 of 26 known bugs and 10 new ones | Crash points are tied to file-system operations; simulated crash equivalence is assumed, not gated (A5). The bound is on workload size | Closest on exhaustive-within-a-bound plus replay. PANORAMA bounds on a fixed workload and enumerates all dynamic decision points in it, and gates each injection class on field-level equivalence |
| **KRONOS** (Mannella et al., DDECS 2026) | Software-based, non-intrusive fault injection into OS-visible FreeRTOS kernel data structures, on a FreeRTOS port that runs on a hosted OS; assumes the fault has already propagated to kernel state; 83,916 injections reported in its slides | Injects data corruption, not control-flow diversion into a recovery path. FreeRTOS has no unwinding recovery to judge (A2). Runs on a hosted port, not the target binary | Different fault (a panic, not a bit flip) and different question (does recovery preserve safety and liveness). The binary under test is the real Cortex-M ELF |
| **Hopter evaluation** (MobiSys 2025, Section 6) | Hand-picked fault injection: one lock-holding out-of-bounds write (§6.2.3), a few panics and overflows on a drone (§6.3.3), one fault in an IoT gateway (§6.4); recovery latency with and without concurrent restart (Table 4) | No exhaustive enumeration, no repeated recovery trials, no safety or liveness check of a restarted instance running beside an unwinding one (§4.2.2 argues it, does not test it) | Section 1.4. PANORAMA tests that argument at every reachable panic point |
| **Panic Recovery in Rust-based Embedded Systems** (PLOS 2023 workshop) | Reports the authors' experience implementing stack unwinding and panic recovery in a Rust soft real-time embedded OS, and the feasibility of unwinding given overhead and complexity | A description of the mechanism under test, not a testing method | It is the mechanism PANORAMA tests |

**Sources**

- LFI: https://infoscience.epfl.ch/record/139395 and https://infoscience.epfl.ch/record/147244
- fail-rs: https://docs.rs/crate/fail/0.5.0/source/README.md
- FATE and DESTINI: https://www.usenix.org/conference/nsdi11/fate-and-destini-framework-cloud-recovery-testing and https://research.cs.wisc.edu/wind/Publications/fate-destini-nsdi11.html
- ALICE: https://www.usenix.org/node/186195
- CrashMonkey and ACE: https://usenix.org/conference/osdi18/presentation/mohan
- KRONOS: https://arxiv.org/abs/2603.25666
- Hopter: https://par.nsf.gov/biblio/10618199-hopter-safe-robust-responsive-embedded-operating-system
- Panic recovery workshop paper: https://par.nsf.gov/biblio/10466894

**Also read for this revision:** Hopter source at `6d8b6f6`; QEMU v6.2.0 `hw/arm/netduinoplus2.c` and `hw/arm/stm32f405_soc.c`.

**Verification debt (required before submission):**

1. Hopter evaluation: Section 6 and §4.2.2 were read (Section 1.4). Confirm section numbers and wording against the PDF itself before submission. If a concurrent-restart safety check turns up that the summary missed, RQ2 narrows and RQ1 becomes the whole paper.
2. FATE/DESTINI: full text read (§4.1–4.4, §6). Re-check the quoted section numbers when writing the related-work section.
3. Full text of CrashMonkey, to confirm how crash-state equivalence is argued.
4. Full text of KRONOS and of the PLOS paper.
5. Not reviewed at all: forward citations of Hopter, Theseus and RedLeaf, Hubris and Tock, and the SWIFI literature on fault-model validation. No claim in this document rests on them.

---

## 13. Future work (moved out of the first paper)

Each item is designed in an earlier revision (`docs/archive/`) and is deliberately not part of this one.

- **Second object O2 and the guarded reader, B2c and RQ3.** An all-atomic seqlock configuration object, naive and guarded readers, and an application-level mitigation evaluated for bad reads prevented, reads rejected, latency and liveness. "Application-level mitigation is the natural follow-up" and the basis of a second paper. Its V-ORD disassembly gate and Loom model belong with it.
- **Seeded bugs 2, 3, 4 and 5**, the O2-related and critical-section cases; bugs 3 and 4 are specified in Section 8.1.
- **Calibration cases tied to the removed object:** the heartbeat-lies case and the GDB-path `oracle-invalid` test.
- **A second runtime or second workload.** Not planned until the compiler axis (Section 7.3) is reported.
- **Hardware agreement (V6)** on STM32F412-Discovery.
- **Bit-band alias handling beyond the `oracle-invalid` rule.** The alias range is live on this machine (Section 5.2); the firmware does not use it.

---

## Appendix A — Changes from revision 7

| Ref | Source | Change |
|---|---|---|
| D0.1 | Decision 0 | O2, both readers, B2c, RQ3, V-ORD, the Loom model, heartbeat-lies and the bit-band mapping moved to Section 13. O1 ring kept |
| D0.2 | Decision 0 | RQ3 deleted from the paper story; one future-work paragraph remains |
| D0.3 | Decision 0 | Claim rewritten as "exhaustive panic-point enumeration, equivalence-gated injection and a value-level oracle, validated on one RTOS and one workload". "Certified injection" dropped (Section 1.1) |
| D0.4 | Decision 0 | Paper question is RQ1; RQ2 is the case-study finding. H1 is led as the falsifier of Hopter's ownership claim (Move 4) |
| P1.5–6 | Priority 1 | Eight sources read at abstract level and annotated with findings (Section 12). Novelty paragraph written as a claim. Full-text debt listed, not hidden |
| P1.7 | Priority 1 | Threats row for overlap with Hopter's evaluation, and Section 1.4 |
| P2.8 | Priority 2 | 31-site gap explained in revision 6 (`pilot/P06`, FACT-SVC254); recorded as a finding in Section 1.3 |
| P2.9 | Priority 2 | ADR-004 five freeze steps kept verbatim but demoted to the optimisation path (ADR-004b); two-pass replay is the primary design (Move 6) |
| P2.10 | Priority 2 | Five scanner fixes and gate R remain in Section 7.1 |
| P2.11 | Priority 2 | Repo: `validation/test_V7_campaign.py` renamed to `test_V9_campaign.py`; README, Makefile and blueprint updated |
| P3.12 | Priority 3 | Revisions 5, 6, 7 archived in `docs/archive/`; one canonical `docs/proposal.md` |
| P3.13 | Priority 3 | Publishing the pilot data release with a sha256 is a repo action not yet done (Section 8, Reproducibility) |
| P3.14 | Priority 3 | V6 placeholder wording replaced by "threshold set from measured jitter in V6 calibration runs" |
| P4.15 | Priority 4 | Pilot findings lead the motivation (Section 1.3); stated as what was found, not as validation |
| P4.16 | Priority 4 | [E]/[D]/[A]/[H] labels kept |
| M1 | Move 1 | State class is an adaptive abstraction refined on observed disagreement; H4 becomes a measurement with held-out prediction (Section 3.3) |
| M2 | Move 2 | Lemma 1 with proof sketch and four bounded caveats (Section 3.4) |
| M3 | Move 3 | Compiler variation is the single generalization axis (Section 7.3) |
| M6 | Move 6 | Two-pass deterministic replay replaces the value-patch dependency. Added: the marker-stop perturbation risk and the determinism-under-stops check (Section 5.1) |
| M7 | Move 7 | Gate chain collapsed to three parallel workstreams; V-SCHED folded into the V1 and V5 rerun; V2′(P, X) concurrent with R (Section 9) |
| M8–9 | Moves 8, 9 | Equivalence study as a standalone artifact; publication units (Section 9.1) |

### Corrections after the review of rev 8

| Ref | Review point | Change |
|---|---|---|
| R8.1 | Pass-2 marker location under icount drift | Markers found by PC breakpoint; Pass-1 icount only a sanity bound with a drift model (superseded: the icount bound is removed, ADR-004 Amendment 1); `oracle-invalid` rule rewritten (5.1) |
| R8.2 | Determinism check validates the wrong thing | Check limited to marker-independent predicates; read verdict rests on V3′ (5.1) |
| R8.3 | Lemma 1 unique path | Caveat 4: multi-predecessor source blocks (3.4) |
| R8.4 | Hopter evaluation unread | Section 6 and §4.2.2 read; Section 1.4 rewritten with findings; residual debt is checking against the PDF |
| R8.5 | Two-pass cost; schedule check baseline | 2× cost stated; schedule check on the Pass-2 trace (4.2, 9) |
| R8.6 | H2 bound, n=50 | H2 bound measured in the E1 dry run and frozen; 50 pairs for Pd and E (6.3) |
| R8.7 | FATE/DESTINI difference | Full text read; four stated differences, and a concession that clustering by recovery behaviour is prior art (12) |
| R8.8 | S_read representativeness | Same-path, natural torn read via seeded bug 1, field-space coverage, and the stated multi-object limit (5.5) |
| R8.9 | Shift constant or data-dependent; invalid rate | Shift measured per marker kind in V3′; 5% invalid-rate cap preregistered (5.1) |
| R8.10 | H3 power | Planning rule: confirmatory only if the dry run finds at least 3 signatures; power by simulation from observed counts (2.4) |
| R8.11 | H4 interesting threshold | Preregistered interpretation (80% accuracy at 20% of points), not a gate (2.4) |
| R8.12 | Pd and E sample | 50 pairs, reported per class, structural argument stated as weaker evidence (6.3) |
| R8.13 | V6 framing | Emulation-validated method, hardware as stated limitation (10) |
| R8.14 | Polish | FACT-000 defined; RQ1/RQ2 roles tightened; signature fields justified; compiler-axis rationale (1.1, 2.3, 7.3) |

**Two places where this revision departs from the change lists, and why**

1. **V8-lite stays in paper 1.** The change list puts V8 outside the first paper. With O2 removed, H1 has no naturally unsafe object, so a zero O1 count is uninformative unless the oracle is shown to see exposure on that read path. Seeded bug 1 provides that, so it stays on the critical path. Bugs 3 and 4 are deferred.
2. **The bit-band premise.** The change list says `netduinoplus2` does not enable bit-banding. In QEMU v6.2.0 the machine uses the STM32F405 SoC, which does enable it. The sentence is therefore "checked and unused", with an `oracle-invalid` rule, not "not enabled".

**One risk the change lists did not name.** The two-pass design says marker stops are identical across passes. They are not: Pass 2 adds stops that Pass 1 lacked, and each stop shifts SysTick by about 188 instructions. Section 5.1 handles this with an identical stop schedule across all comparisons and a determinism-under-stops gate, and it treats failure as `oracle-invalid`.
