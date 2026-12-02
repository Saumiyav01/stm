Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Panic-Point Enumeration for UnwindingBased Recovery: An Externally Observed
Study of Hopter on Cortex-M4
Project proposal, revision 5 (reviewer-ready). Marks: ✓ means checked against a source
opened for this revision (Appendix B). [verify] means not yet confirmed; the prior-art
check and pilot in Section 13 resolve it before any infrastructure is built. This revision
answers the five review priorities. Appendix A lists every change, including claims
retracted.

Summary
Hopter is a Rust RTOS for microcontrollers without an MPU. It recovers from panics by
unwinding and restarting tasks, and can start the replacement instance while the failed
one is still unwinding. Its published evaluation tests recovery with a handful of handplaced panics. It does not check what the replacement instance sees or what state the
cleanup leaves behind.
This project contributes a panic-point enumeration method (the main contribution):
automatic discovery of every panic site in a bounded code region, injection at each, and
an externally observed oracle that reports safety, liveness, availability and eventual
recovery separately. Hopter is the case study. The central experiment (F10) asks: can the
system recover correctly when the failed task is still unwinding while its replacement is
already executing, compared with restart-after-unwind and no restart?
Scope is cut to the enumeration tool and F10 first. Everything else is staged behind gates.
I read the full Hopter paper for this revision. It confirms the evaluation gap and supplies a
concrete configuration pair for F10 (concurrent restart versus the paper's own opt-out). It
does not contain five claims that earlier revisions treated as documented, so those are
now unverified.
Review priority

Addressed in

What changed

1. Establish novelty

Section 2

Capability matrix, the exact uncovered
conjunction, sharpened statement, Gate A
status

Page 1 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Review priority

Addressed in

What changed

2. Validate panic injection

Sections 7 and
8

Two injection mechanisms, an unwindervisible state vector, an equivalence protocol
with acceptance criteria

3. Strengthen the oracle

Section 9

Trust model that excludes heartbeats and
target trace; exact memory snapshots;
output-stream liveness

4. Refine recovery
semantics

Section 10

Four orthogonal predicates (safety, liveness,
availability, eventual recovery) replace the
single decision list

5. Reduce scope

Sections 4 and
11

Stage 1 is the tool plus F10; the matrix
shrinks from about 10 hardware cells to 8

1. Problem and gap
Microcontrollers without an MMU or MPU share one address space between tasks,
interrupt handlers and the kernel, so a panic or half-finished update in one task can affect
the rest. Hopter adds software-only recovery for this setting. The question this project
asks is narrow and testable: after a task panics on Hopter, is the system correct again,
how late, and what did the replacement instance see on the way?
What the Hopter paper shows ✓ (MobiSys 2025, Sections 3 to 6).
Under finite-stack semantics, every function call is a potential panic site, because
each prologue checks free stack space. Stack overflow, out-of-bounds access and
failed assertions all become panics.
The unwinder runs in the panicked task's own context, so the scheduler keeps
switching and higher-priority interrupts can nest during unwinding. It runs drop
handlers through landing pads.
A restartable task restarts from its entry closure. Values on the heap or in statics
persist across restarts.
Concurrent restart: the replacement instance runs immediately, concurrently with
the unwinding of the previous one, and the unwinding instance drops to the lowest
priority. The paper states that Rust ownership removes races between the two

Page 2 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

instances, and that programmers may opt out of concurrent restart "to prevent the
restarted task from observing logically inconsistent data". Opting out reuses the
unwound task's context.
An interrupt handler that panics terminates, releases its resources and returns from
the exception. It reruns if the interrupt is still pending. Hopter cannot recover from
interrupt-stack overflow.
What its recovery evaluation consists of ✓.
A serial server with two clients: one out-of-bounds write in one client while it holds
the server lock. After restart, "both client tasks proceed as normal". A comparison
with Tock (deadlock) and FreeRTOS follows.
The drone: deliberate panics in tasks and handlers during hover, plus panic and stackoverflow tests with 4 and 10 recursions in the stabilizer task (Table 4). Recovery
latency is the time from the error to the restarted instance's entry function.
The IoT gateway: one buffer overflow in the console task while the data plane keeps
forwarding.
The gap. These are single, hand-placed faults. Nothing reports what the replacement
instance reads while the old one is still unwinding, how it interacts with locks held by the
demoted instance, or whether shared data is consistent after recovery. The metric is
restart latency, not time to a correct state. The authors know the risk, since they offer the
opt-out, but the paper does not measure it.
This is a study of what happens after a panic. Wrong state that triggers no panic is out of
reach of any panic-based cleanup, so it is out of scope.

2. Novelty (priority 1)
2.1 What existing techniques cover
Legend: P injects panics or unwinding-triggering faults; A discovers sites automatically; S
covers sites systematically; O uses an oracle independent of target code; C checks postrecovery shared-data consistency; V covers restart/unwind overlap; E targets MPU-less
embedded Rust.
Work

P

A

S

O

C

V

E

Basis

Hopter evaluation
(MobiSys 2025)

✓

✗

✗

✗

✗

latency
only

✓

✓ full text

Page 3 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Work

P

A

S

O

C

V

E

Basis

fail-rs fail points

✓

✗ (handplaced
macros)

✗

✗

testdefined

✗

?

✓
README

KRONOS,
FreeRTOS
campaigns (2026)

✗
(kerneldata
faults)

partial

✓

✓

partial

✗

✗ (C RTOS)

✓ abstract

File-system crashconsistency tools
(ALICE,
CrashMonkey)

✗ (crash
points)

✓

✓

✓

✓

✗

✗

memory
[verify]

Theseus, RedLeaf
recovery designs

?

?

?

?

?

?

✗ (MMUbased, per
Hopter
Section 7)

not
checked
[verify]

Studies of Rust panic bugs (for example a dataset of 102 real panic bugs from popular
crates) address finding and repairing panics, not testing recovery from them ✓. They
motivate the problem and are not competitors.

2.2 What none of them covers
Each property exists somewhere. The conjunction that this project targets does not
appear in anything surveyed:
1. automatic enumeration of panic sites, including the stack-check site at every function
call that finite-stack semantics creates;
2. an oracle that reads memory and I/O from outside the target and never trusts task
heartbeats or target trace;
3. checking of post-recovery shared-data consistency, not only that tasks resume;
4. restart/unwind overlap, where a replacement runs against a half-cleaned-up
predecessor;
5. all of the above on an MPU-less embedded Rust kernel.
This is a statement about what I found, not a proof of absence. The searches were limited
(Section 2.5).

Page 4 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

2.3 Novelty statement
Hopter's published evaluation tests recovery with hand-placed single panics and
measures restart latency. We present panic-point enumeration: automatic discovery
and systematic injection at every dynamic panic site of a bounded region, judged by
an externally observed oracle that separates safety, liveness, availability and eventual
recovery. We apply it to measure, for the first time, what concurrent restart does to
shared state, lock interactions and recovery time, against the opt-out configuration
and against no restart.

2.4 What is not novel
Panic injection is software-implemented fault injection. The contribution is the
coverage method, the oracle and the target.
Pre-registration and the T0a/T0b split are rigor, not novelty.
Results that follow from Rust semantics (a guard releasing a lock on drop) are
confirmations, kept small.

2.5 Prior-art status and Gate A
Claim

Status

Evidence

L2: Hopter's evaluation lacks
systematic injection, an external
oracle and consistency checks

Confirmed ✓

Full text, Section 6 (hand-placed
demonstrations, latency metric)

F10 untested for consistency

Confirmed ✓

Concurrent restart evaluated for
latency only; opt-out mentioned,
not measured

L1: no systematic panic-site study
of an embedded Rust RTOS
exists

Not found, not
proven

Searches on Hopter, panic
injection, fail points, RTOS fault
injection returned nothing
matching

Remaining checks before the schedule is committed: forward citations of the Hopter
paper; the 2023 workshop paper on panic recovery (source of concurrent restart);
Theseus and RedLeaf recovery evaluations; Hubris and Tock fault-handling

Page 5 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

documentation; the systematic fault-injection literature (library-level injection at call
sites, failure-set exploration in distributed systems); and an email to the authors.
Gate A rule. Continue only if L1 survives and at least one of these holds: no systematic
enumeration exists elsewhere, F10's consistency is untested, F11 (Stage 2) is untested. F10
is already confirmed untested. Tentative decision: continue to the pilot. If L1 fails, narrow
the method claim to an extension of the prior work found, keeping F10 as the contribution.

3. Research questions and hypotheses
RQ

Question

Evidence

RQ1 (method)

Does exhaustive panic-point
enumeration reveal recovery
failures that hand-placed or
randomly sampled injection miss,
and how many distinct outcome
classes does a region contain?

Distinct failure signatures found
versus injections for three
strategies, resampled offline from
E1

RQ2
(correctness)

Under concurrent restart (B1c), in
which site and state-class cells
does recovery violate safety or
liveness, compared with restartafter-unwind (B1r) and no restart
(B0)?

Paired QEMU sweeps, hardware
confirmation

RQ3 (trade-off)

What does overlap buy in
availability and cost in
correctness, and does an
application-level dirty-flag guard
(B2c) close the gap, at what cost?

QEMU sweeps, hardware timing
mode

Pre-registered hypotheses. All are falsifiable and a null result is reportable.
H1: B1c has strictly more sites with an inconsistent read by the replacement than B1r.
Paired analysis: sites where only B1c violates versus only B1r violates, exact sign test.
H2: with a medium-priority CPU-bound task present, a replacement that blocks on a
lock held by the demoted unwinding instance suffers unbounded delay unless priority
inheritance exists. Whether Hopter has inheritance is unverified, so H2 is stated as an
observation question and the pilot fixes its direction.

Page 6 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

H3: B1c has shorter outage duration than B1r for deep unwinding (consistent with the
paper's Table 4) but at least one site violates safety.
H4: B2c converts every B1c inconsistent read on a guarded object into a detection
event.

4. Scope and staging (priority 5)
Stage

Contents

Condition

Stage 1 (committed)

Enumeration tool, injector
validation, oracle, F10 on QEMU,
hardware confirmation and
timing for F10

Always

Stage 2 (optional)

F5 reduced grid (panic during
unwinding), F4 two-point (IRQ
panic before and after flag clear),
F11 restart-storm magnitude

After Gate C, with at least
6 weeks slack

Deferred (future work,
not in the plan)

F2 as a separate class (folded
into F10 as a priority factor), F6
UART sweep, F7 stack-overflow
boundary, F9 no-panic boundary,
F12 kernel-reachable cleanup, Breset, footprint, a hardwareisolated comparison arm, a
FreeRTOS reference

Not planned

In scope: accidental panics in safe-Rust application tasks on Hopter, with cleanup and
restart paths, one Cortex-M4 board, one workload. Out of scope: malicious unsafe , DMA
faults, glitching, kernel bugs (the kernel is the system under test, not an injection target),
dynamic allocation, networking, multicore, and any timing claim from QEMU.

5. System under test, configurations and platform
System under test: Hopter, built with its customized compiler. The version to pin is
unconfirmed [verify]. The paper reports about 15,000 lines, with fewer than 1,000 unsafe
✓. Hopter is a research prototype, so findings may describe an immature codebase and
not software-only recovery as a design point.

Page 7 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Unverified claims. Earlier revisions treated these as documented. The MobiSys text does
not contain them. They may sit in the 2023 workshop paper, the crate documentation or
the source, or be wrong. They are observed, never assumed.
priority inheritance during unwinding
a panicking() query and a Mutex that does not poison automatically
a bound of one concurrently restarting instance per task
a reliable computing base that loops on a panic inside it
the conditions under which concurrent restart applies (the paper says "when
possible")
Configurations (the F10 design axis).
Config

Spawn and restart

Purpose

B0

Non-restartable: unwinds, releases,
terminates

Baseline: what cleanup leaves behind
with no replacement

B1r

Restartable with concurrent restart
opted out (context reuse): replacement
starts after unwinding completes

Restart without overlap

B1c

Restartable with concurrent restart
(the paper's default)

The overlap under test

B2c

B1c plus an application-level dirty-flag
guard

Tests a cheap mitigation

B2c mechanism. A wrapper marks the shared object dirty on entering the critical section
and clears the flag on normal exit. If the guard is dropped during unwinding, the flag stays
set. Accessors that see it raise a detection event. This needs no kernel support and no
panicking() API, which replaces revision 4's dependence on that unverified API. The
opt-out's API name and exact semantics are a pilot question.
Platform. Hardware: STM32F412G-Discovery, the Cortex-M4 board the authors used for
their microbenchmarks ✓ (confirm stock [verify]). Hopter's documentation lists the
STM32F4 and F0 families and says adding a microcontroller means defining a vector table,
so a QEMU Cortex-M4 machine (for example mps2-an386) is a plausible deterministic
target [verify that Hopter runs on it]. The DWT cycle counter is confirmed on the chosen
chip by reading the no-cycle-counter bit of DWT_CTRL. QEMU does not emulate it.

Page 8 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

6. Central experiment: F10, overlap of restart and unwinding
Scenario. A restartable producer task S (priority p) updates shared objects. It panics at an
enumerated site inside the update. The unwinding instance U drops to the lowest priority
and runs only when nothing above it is runnable. The replacement S′ starts at priority p
(B1c). A consumer task C reads the shared objects. In B1r, S′ starts only after U finishes. In
B0 there is no S′.
Workload objects.
O1: a Mutex-protected ring buffer. The update writes a record, then publishes the
index. Invariants: indices in range, published slots hold complete records with
consecutive sequence numbers.
O2: a staged-update object in static memory with a guard whose drop rolls back to
the last committed value. Between the panic and U's drop, O2 is inconsistent.
Invariant: payload checksum equals the commit marker. S′ and C can read O2 in that
window, which is exactly the logical inconsistency the paper's opt-out avoids.
M: an optional medium-priority CPU-bound task, to expose inversion. A demoted U
holding O1's lock starves behind M unless something boosts it.
Environment factors. hog M {absent, present}; unwinding depth {shallow, deep (guards
nested about 6 calls down)}.
Measured per run. Fault time t0; replacement entry t1 (comparable to the paper's
recovery latency); replacement's first access to O1 or O2 t2; unwinding completion t3;
first correct subsystem output t4. Outcomes are the tuple in Section 10.
Why this is the strongest question. It is testable, anchored in a mechanism the authors
acknowledge, and unmeasured in the paper. It also separates three things: whether
recovery is safe (does S′ or C read half-cleaned state), whether it is live (does S′ block
behind a demoted holder), and what it costs (restart latency versus consistency).

7. Panic-point enumeration algorithm (contribution C1)
Inputs: the ELF image with debug info and unwind tables; a deterministic workload; a
region R (an entry symbol or address range plus a window); the configurations and
environment factors from Section 6; the oracle from Section 9.
Definitions.

Page 9 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

A panic site is a code address where a panic can originate. Classes: P (the stackcheck prologue of every function, which finite-stack semantics makes a potential
panic site), E (a compiler-inserted check: a branch to a panic block for bounds,
overflow, unwrap , expect , assert ), X (an explicit panic! call), D (any of these
inside drop-handler code, flagged because panics there are deferred or special).
A dynamic point p = (site s, occurrence k, instruction count n): the k-th execution of s
inside R's window.
The state class σ(p) = (held-lock multiset, live-guard depth, unwinding depth,
IN_DROP flag, priorities of runnable tasks), read from target memory by the host
through symbols, never by target code.
Algorithm.
1. Static scan. Walk the call graph reachable from R's entry in the disassembly and
collect Σ = sites of classes P, E, X, D. Indirect calls are resolved from golden traces.
Unresolved ones are listed, not guessed.
2. Golden trace. For each configuration and environment, run the workload on QEMU
with deterministic instruction counting. Record every execution of a site in Σ inside
R's window, giving the point set P with counts n and state classes σ(p).
3. Inject. For each point p, configuration c and environment e: run from reset to count n,
apply the injection action for p's class (below), continue to a fixed horizon, and let the
oracle read exact memory snapshots at fixed checkpoints. Store (p, c, e, σ(p),
outcome tuple, failure signature). Re-running from reset avoids depending on
snapshot support with instruction counting [verify].
4. Group. Cells are (site class, state class). Counts per cell are exact. Outcome
distributions are compared across configurations on the same points (paired design).
5. Optional pruning ablation. Partition points by (s, σ). Run one representative plus two
random members per class and measure how often members agree (homogeneity). If
homogeneity is below 95 percent, make no pruning claim. The default is to run every
point, since the sweep is small enough.
6. Hardware confirmation. Draw up to 200 points per cell, stratified by state class. Inject
through a hardware breakpoint at the site address with an occurrence counter,
halting briefly at the injection instant. Timing mode instead uses a test-only hook
compiled into a small chosen set of sites, so nothing halts the core.
Injection actions and the natural path each one reuses.

Page 10 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Class

Action

Natural counterpart for validation

P

Make the prologue take its failure path
so the trap enters the unwinder as a real
overflow does (for example by making
the stack check fail for that call).
Mechanism to be confirmed in the pilot
[verify]

Run the same code with a task stack
limit just below what that call needs

E

Divert execution to the panic block the
failing branch would reach, with operand
registers set as the failing condition
would set them where determinable

Force the failing condition in a test build
(an out-of-range index written by a testonly injector)

X

Divert to the call of the panic entry

A test input that makes the assertion
false

D

As above, inside drop code

As above

Cost. Runs = |P| × configs × environments. The pilot estimates |P| at roughly 500 to 2,000
for one region. With 4 configurations and 4 environments that is 8,000 to 32,000 QEMU
runs at an estimated 1 to 3 seconds each, about 2 to 27 hours.
Claim and its limit. Systematic coverage of the reachable panic sites in region R under the
golden-run workload, with outcomes grouped by observed state class. Not claimed:
exhaustiveness over histories (a site reached with a different lock set can behave
differently, which is why σ is recorded and pruning is only an ablation), coverage outside
R, or any timing result from QEMU.

8. Validating the injector (priority 2)
The aim is evidence that an injected panic puts the unwinder in the same state as a natural
one. This can be shown empirically on a sample and argued structurally. It is not a proof.
Structural argument. For class P the injection enters the same trap and unwinder entry
that a real stack overflow uses. For E and X it reaches the same panic block or entry. The
remaining differences are panic-message arguments, which the unwinder should not
consume. The pilot confirms that by reading the unwinder's code path [verify].
Unwinder-visible state vector V, captured at unwinder entry and at each landing pad:
1. callee-saved registers and the stack pointer as the unwinder sees them;

Page 11 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

2. the frame chain from the top frame to the task entry (function and canonical frame
address);
3. the sequence and order of landing pads invoked;
4. the set of live drop obligations (guards and objects with drop handlers);
5. the locks held;
6. task-local flags (IN_DROP, OVERFLOWED, the stack boundary);
7. the task's priority, state and stacklet list;
8. scheduler effects of the panic (the demotion, and for B1c the creation of the
replacement: closure clone and reference counts).
Protocol.
1. Choose a stratified sample of at least 30 sites per class (all of them if fewer exist).
2. For each, produce the natural counterpart from the table in Section 7 and capture V in
both runs.
3. Accept a class only if items 2 to 8 are identical in every pair and item 1 matches on
callee-saved registers and the stack pointer.
4. Run both versions through the full oracle. The outcome tuples must also agree.
5. A mismatch is classified as benign argument difference, injector bug (fixed, rerun) or
true semantic gap. A class with an unresolved gap is reported as approximate
injection and excluded from the headline claim.

9. Oracle independent of heartbeats and target trace (priority 3)
Trust model. The oracle uses only three inputs.
T1, memory read by the host. On QEMU the virtual machine is paused at fixed
instruction counts and memory is read exactly, so there are no torn reads and no
dependence on a target version counter. On hardware the host halts at checkpoints in
correctness mode (no timing claims there), or reads without halting with a doubleread check.
T2, I/O effects captured outside the CPU. The workload's real outputs (sequencenumbered frames on a UART, GPIO levels it drives as part of its job) are captured by an
external logic analyzer or serial sniffer.
T3, a time base the target cannot touch: QEMU instruction count, the DWT cycle
counter read from outside, or the analyzer clock.

Page 12 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Not used as classification inputs: task heartbeat counters, on-target trace or log text,
and any self-reported status. Trace stays as diagnostics only. The hardware watchdog
stays as a safety net that resets a hung board, and its kicking is never read as evidence of
health.
Invariant specification. A host-side declarative file names each shared object by symbol
and type (read from debug info) and gives its predicates: ring-buffer indices in range,
slots complete, sequence numbers consecutive, O2's checksum equal to its commit
marker, no mutex whose owner is a terminated task. The target contains no checking
code. Reading kernel lock state needs a stable layout, so the pilot checks it and falls back
to behavioral detection (a task blocked beyond a bound) if not [verify].
Read safety. On QEMU a memory-access plugin records every read of the shared objects'
address ranges by any task. A read that happens while an invariant is violated is an
inconsistent read, found exactly and without any target cooperation. On hardware only
downstream effects and persistent violations are visible, which the report states.
Liveness witness. Progress means correct frames arriving in the captured output stream
within a bound, compared against the golden stream. This replaces heartbeat counters,
since a corrupted task can keep a heartbeat ticking.
Oracle validation (Section 12): planted corruption must be detected, golden runs must
produce no false positives, and a heartbeat-lies test must pass.

10. Recovery semantics (priority 4)
The single decision list is replaced by four independent predicates computed per run. No
predicate depends on another's order, so there is no first-match-wins ambiguity.
Timeline: fault at t0; recovery window W (pilot-derived); horizon H.
Predicate

Meaning

Measured as

Safety

Nothing bad happened to data

Three bits: S-state (shared-object
invariants hold once cleanup
completes), S-read (no task read a
violating state, QEMU plugin), Sisolation (non-faulted subsystems'
outputs match golden)

Page 13 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Predicate

Meaning

Measured as

Liveness

Everything that should run,
runs

L-others (no other task blocked
beyond bound B) and L-replacement
(replacement completes its first
iteration within a bound). Reports
maximum blocked time and
distinguishes blocked-forever from
late

Availability

How long the service is lost

Outage duration D-out from t0 to the
first correct output of the faulted
subsystem, and the number of missed
deadlines of other tasks

Eventual
recovery

Back to golden behavior and
staying there

R: from some t_R no later than t0 + W,
K consecutive periods (K = 10, to be
fixed by pilot) match golden and Sstate holds, with no reset. Not
applicable for B0

Terminal system events are orthogonal to these and recorded separately: not fired (T0a, a
harness bug, triggers a rerun), fired and masked (T0b, no deviation on any channel,
reported as a result), hang (stall beyond the host timeout, logged before any watchdog
reset), reset (with or without decodable diagnostics). A detection event (a dirty flag
seen, an assertion, a checksum mismatch) marks any safety violation as detected,
otherwise silent.
Derived labels for reporting. The tuple is primary. These labels are functions of it.
Label

Condition

Recovered clean

All safety bits true, liveness true, R true

Recovered with exposure

R true, but S-read or S-isolation false (looks
recovered, consumed inconsistent data)

Safe but stuck

Safety true, liveness false

Unsafe but running

Safety false, liveness true

Contained, not restarted

B0 only: safety true, liveness true, R not applicable

Page 14 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Label

Condition

Hang, Reset

The terminal events above

The dangerous cell is recovered with exposure, since it is the one a test that only checks
"tasks proceed as normal" would call a success.

11. Experimental matrix and statistics (priority 5)
ID

Experiment

Design

Runs

Platform

Serves

E1

F10 enumeration

4 configurations × 4
environments × every
point in R

about 8,000 to
32,000

QEMU

RQ1,
RQ2

E2

Injector validation

3 classes × at least 30
sites × (injected, natural)

at least 180

QEMU

Section
8

E3

Hardware
confirmation

4 configurations × hog
{off, on} = 8 cells × 200
stratified points

1,600 (about 4.4 to
13.3 hours at 10 to 30
s each)

Board

RQ2

E4

Recovery timing

10 sites × 30 repetitions ×
B0, B1r, B1c × hog {off, on}

1,800

Board,
timing
mode

RQ3

E5

Strategy comparison

Resample E1: hand-placed
(one site per task),
random 10, 25 and 50
percent of points, full

no new runs

Offline

RQ1

not budgeted

Both

Optional

enumeration
E6 to
E8

Stage 2: F5 grid, F4
two-point, F11
magnitude

Only after Gate C

Statistics. QEMU sweeps report exact counts and no intervals, because they enumerate a
population. Configuration comparisons are paired by point: for H1, count points where
only B1c violates versus only B1r violates and apply an exact sign test. Hardware
randomized cells report Wilson 95 percent intervals (about ±7 points at n = 200), seeds
logged for replay. There are no pooled significance claims across cells. The B0-versus-B1
effect size that would change a conclusion is fixed from pilot variance before registration.

Page 15 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Triage. Failures are clustered by signature (outcome tuple, site, last progress marker,
state class). One representative per cluster is root-caused and labeled harness bug (fixed,
rerun), Hopter bug or design limit, with a second representative for clusters above 50
runs. Every label carries its cluster size. Triage is capped at about 50 hours and the cap is
reported.

12. Validation strategy
ID

Check

Pass criterion

V1

Golden determinism

100 QEMU golden runs have identical instruction
traces and memory snapshots; 1,000 hardware
golden runs set the jitter tolerance

V2

Injector equivalence (Section 8)

Every accepted class has identical state vectors
and agreeing outcomes on the sample

V3

Oracle validity

Planted corruption detected in 100 percent of
cases; zero false positives over 1,000 golden runs
per mode; a heartbeat-lies test (heartbeat ticks
while memory is corrupted) is flagged

V4

Injector-off identity

A build with the test hooks compiled out and one
with them present but unfired have identical
golden traces

V5

Harness health

T0a count is zero per cell, or the cell is rerun

V6

QEMU versus hardware
agreement

Outcome-tuple agreement on a stratified
sample meets a pre-registered threshold
(placeholder 90 percent), with disagreements
triaged and reported

V7

Pruning homogeneity

At least 95 percent of classes homogeneous, or
no pruning claim

V8

Seeded-bug detection

Five deliberately seeded recovery bugs (for
example a drop handler that forgets to roll back,
a guard that never releases) are all found by the
enumeration. This shows the method has
detection power

Page 16 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

13. Pilot, gates and schedule
Days 1 to 2: finish the prior-art check (Section 2.5), including the 2023 workshop paper
and an email to the authors.
Week 1, afternoons: manual pilot (about 20 hours). Build Hopter and its example, trigger
by hand with a debugger one panic in a lock-holding task under B1c, and answer these:
Does Hopter run on a deterministic QEMU Cortex-M4 machine with instruction
counting? This gates the whole design.
What are the opt-out API and the conditions for concurrent restart ("when
possible")?
Does priority inheritance exist, and does a demoted unwinding instance holding a lock
starve behind a medium-priority task?
Which injection mechanism works for class P, and does diverting to a panic block
produce the same unwinder entry state (the first check for Section 8)?
Can the host read held locks, guard depth and unwinding depth from outside?
Can a QEMU memory-access plugin trace reads of the shared objects?
How long does a recovery and a run take, to seed the thresholds?
Gate A (end of week 2). The novelty rule in Section 2.5, plus the toolchain building and
running within the time box. Otherwise narrow or drop.
Phase

Weeks

Cumulative

Gate

P0 Prior art and pilot

2

2

Gate A

P1 Rust and embedded
fundamentals

4

6

P2 Bring-up on QEMU and the
board

6

12

Gate B: Hopter runs
deterministically on QEMU and
on the board

P3 Workload with O1, O2 and M;
QEMU oracle and invariant
spec

3

15

Golden determinism (V1)

P4 Enumeration tool, injection
mechanisms, injector validation

5

20

Gate C: V2 passes for at least
one class, one region swept end
to end

Page 17 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Phase

Weeks

Cumulative

P5 Pre-registration, E1
campaign, triage

5

25

P6 Hardware oracle, calibration,
E3 and E4

5

30

P7 Write-up

4

34

Gate

Total about 34 weeks (about 510 hours at 15 per week), up to about 40 if bring-up slips.
Stage 2 adds 4 to 6 weeks and is optional. The first measurements appear around week 15
and the first campaign around week 21. Pre-registration (decision rules, thresholds,
hypotheses H1 to H4, region and site-selection rules, sample sizes, both oracle modes) is
filed before E1 starts.
Fallbacks. If Hopter cannot run deterministically on QEMU (Gate B), move to hardwareonly enumeration with hardware breakpoints and the DWT counter. The claim weakens to
systematic over a sampled site set, exact counts are lost, and the method contribution
should be reassessed. If the board bring-up exceeds eight weeks, run QEMU only and
report hardware results as future work. Cut order: Stage 2, then E4 timing, then B2c, then
hardware randomized breadth, then the board. Never cut: the QEMU oracle, the
enumeration tool, F10 on QEMU, injector validation and pre-registration.
Before applications: the deliverable is P0 to P3 plus the completed novelty decision.

14. Publication plan and what counts as a result
The paper should not read as a collection of Hopter fault-injection experiments. The
reusable method is the main contribution, and Hopter demonstrates its value.
1. Problem: existing evaluations do not characterize recovery interactions after panics.
2. Method: systematic panic-point enumeration and injection.
3. Oracle: externally observed recovery validation.
4. Case study: Hopter on Cortex-M4.
5. Key experiment: concurrent restart and unwinding overlap (F10).
6. Evaluation: correctness, consistency, timing and collateral effects, with the strategy
comparison (RQ1) and seeded-bug detection (V8) showing the method works.
7. Limitations: bounded regions, one workload, one platform.

Page 18 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Honest ceiling. If the campaign finds violations in F10, the report characterizes where
concurrent restart breaks, with root causes. If everything behaves as documented, the
report is the method, its validation, and the first measurement of the overlap trade-off: a
workshop or technical-report contribution that the proposal commits in advance to
reporting as such. Venue fit (embedded-systems, real-time, dependability and systems
workshops) is [verify] against current calls once results exist.

15. Threats to validity
Threat

Handling

Novelty claim rests on limited searches

L1 stays open until the Section 2.5 checks finish;
Gate A can narrow or end the project

Injected panic differs from a natural one

Section 8 protocol; classes that fail are excluded
from the headline claim

Oracle depends on target-generated
data

Section 9 trust model; heartbeat-lies test (V3)

Sites enumerated but histories sampled

State class recorded; claim limited accordingly;
pruning only as a measured ablation

QEMU differs from hardware

No timing from QEMU; V6 agreement check;
hardware confirmation

Early research prototype

Findings are about this Hopter version on this
chip

Harness bugs mistaken for Hopter bugs

T0a reruns, V4 and V5, cluster triage with a cap

Test-only injector and B2c alter the
system

Hooks compiled out of normal builds (V4); B2c is
application code only

Unverified Hopter behaviors

Observed in the pilot, never assumed (Section 5)

Single board and workload

Stated limitation, no generalization beyond
Cortex-M4 and this workload

Page 19 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

16. Deliverables and open items
Deliverables: (1) pinned Hopter build with setup scripts; (2) the F10 workload; (3) the
enumeration tool (site scan, deterministic replay driver, state-class recorder) and testonly injector; (4) the host-side oracle with invariant specs and the memory-access plugin;
(5) pre-registration, raw results and analysis scripts; (6) the research report with a
related-work table.
Open items: the L1 checks; Hopter version to pin; the opt-out API and "when possible"
conditions; priority inheritance; the five unverified claims in Section 5; whether Hopter
runs on a QEMU Cortex-M4; the class P injection mechanism; kernel lock-state
readability; board stock; snapshot or replay support with instruction counting; and effectsize and threshold values from the pilot.

Appendix A. Changes from revision 4
#

Change

1

Retracted: revision 4 said the paper documents
priority inheritance, a panicking() query, a nonpoisoning Mutex , a one-restarting-instance bound
and a loop on a panic in the reliable computing
base. The MobiSys full text contains none of them.
They are now unverified observations. Revision 3's
opposite claim (no priority inheritance
documented) is equally unconfirmed

2

Added from the paper: the concurrent-restart optout (context reuse), now the B1r/B1c configuration
pair that defines F10

3

Added from the paper: every function call is a
panic site under finite-stack semantics, so class P
sites define the enumeration and give a natural
injection path

4

Added from the paper: the authors' own board
(STM32F412G-Discovery), the exact evaluation
inventory, and the restart-latency definition

Page 20 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

#

Change

5

B2 no longer needs panicking() : it is an
application-level dirty-flag guard (B2c)

6

Novelty: capability matrix, uncovered conjunction,
sharpened statement, Gate A status with L2
confirmed

7

Three research questions with four hypotheses
replace seven RQs

8

Technically precise enumeration algorithm; injector
validated by a state-vector equivalence protocol

9

Oracle trust model excludes heartbeats and trace;
exact QEMU snapshots and a read-tracing plugin

10

Recovery semantics split into safety, liveness,
availability and eventual recovery

11

Scope staged: F10 only in Stage 1; F1 and F2 folded
into F10's arms and factors; F5, F4, F11 in optional
Stage 2; F6, F7, F9, F12, B-reset deferred

12

Validation strategy V1 to V8, including seeded-bug
detection

13

Schedule re-gated (Gates A, B, C): 34 weeks, up to
about 40; pre-registration moved to before the
campaign

Appendix B. Sources checked for this revision
Hopter paper, MobiSys 2025, full text (Sections 3 to 7): evaluation inventory,
concurrent restart and opt-out, interrupt-handler semantics, finite-stack semantics,
boards used.
Hopter crate listing: supported architectures and families, vector-table porting.
fail-rs README: manual fail points that can trigger panics.
KRONOS and a related thesis: FreeRTOS kernel-state fault injection.
A Rust panic-bug dataset paper: panic bugs are common; repair, not recovery testing.

Page 21 of 22

Panic-Point Enumeration for Unwinding-Based Recovery: An Externally Observed Study of Hopter on Cortex-M4

Not opened: the 2023 workshop paper on panic recovery, Theseus and RedLeaf
evaluations, Hubris and Tock documentation, the crash-consistency tools, and
forward citations of the Hopter paper.

Page 22 of 22

