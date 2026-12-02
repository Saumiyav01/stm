# ADR-004: two-pass deterministic replay for value-level oracle reads

Status: accepted (pending user review)

## Context
- The oracle needs the values of O1 (proposal 4.1) and of the reader's copy-out buffer. The
  pinned QEMU 6.2.0 plugin API has no guest-memory value access (FACT-QEMU).
- Moving to QEMU 9.2.0 for `qemu_plugin_mem_get_value` would change the platform of the pilot,
  of the FACT-RSP numbers and of ADR-003, and would put E1 behind one gate (proposal 5.1).
- QEMU 6.2.0 is deterministic under `-icount shift=0,align=off,sleep=off` (ADR-003), so an
  identical second run reproduces the first.

## Decision
Two passes on QEMU 6.2.0 with the flags of ADR-003 (`launch.py` only; no flag change).

**Pass 1 (inject and trace).** `inject()` with the marker PCs added to the plugin's site list.
memtrace v1 logs accesses, SITE hits of the marker PCs and SVC events with the instruction
counter. Task attribution inputs are logged as before: stores to `CUR_TASK_CTXT_PTR`
(FACT-P05) against the PendSV/SVCall/SysTick `.symtab` ranges. Recorded: hit count and icount
of every marker (`o1_read_entry`, `o1_read_return`, `t3`, the horizon).
`t3` is the PC of the last `svc 253` of Pass 1 (FACT-P01B). The horizon is the exit `bkpt`
(FACT-EXIT) or the timeout.

**Pass 2 (replay and read).** Same injection, same marker PCs logged, plus a breakpoint on each
marker PC. At a stop the only gdb actions are memory reads of the watched ranges, then resume:
- `o1_read_return`: the copy-out buffer (`SP + copyout_sp_off`, `rec_size` bytes) and the O1
  `head`/`tail` words;
- the first checkpoint marker after `t3`, and the horizon: the whole O1 ring.

**Why markers are located by PC, not by Pass-1 icount.** Every breakpoint stop shifts later
SysTick delivery by about 188 instructions (FACT-RSP, approximate). Pass 2 has one stop per
marker that Pass 1 did not, so after the first marker every later event sits at a shifted
icount, and nothing shows the shift is exactly constant. Under a fixed stop schedule the run is
deterministic, so the k-th hit of a marker PC is the same dynamic event on every repetition.
Pass-1 icount is only a sanity bound.

**SysTick shift bound.** The k-th hit of a marker, with `s` marker stops before it in Pass 2,
must satisfy `|icount_pass2 - icount_pass1| <= 188 * s + eps` (`SHIFT_PER_STOP`, FACT-RSP).
`eps` is `OracleSpec.shift_eps`; it has no default because it is **not yet measured** (V3').
The shift model is reported, not assumed.

**Resuming past a stop.** FACT-RSP: `c` at a breakpoint re-reports it, and `s` skips the
plugin's callbacks. The driver therefore hops: clear the marker breakpoint, break on the next
instruction (size from the first halfword), continue, restore. This needs the marker to be a
straight-line instruction; a hop that does not land raises `MarkerHopFailed`.

**Identical stop schedule.** Every run in a comparison, including its stop-matched control,
uses the same marker set.

**Integrity rule (`oracle-invalid`, never a recovery failure).** A run is `oracle-invalid`
when (1) a marker PC's hit count differs between Pass 1, Pass 2 and the driver's own stops, or
the horizon read is missing (`marker-count`); (2) a hit leaves the shift bound (`shift-bound`);
(3) any access is logged in the bit-band alias range (`bitband-access`); (4) a
marker-independent predicate differs between the no-stop and the stopped run (`determinism`;
`S_read` is excluded, it needs marker values). An invalid run has no predicate values and no
label. Rate cap 5% per cell (preregistered); invalid runs are always counted.

**Bit-band.** The SRAM alias `0x22000000-0x23FFFFFF` is live on this machine and memtrace v1
did not log it (FACT-BITBAND, pilot/P08a_bitband.md). memtrace now emits `EV_ALIAS` (kind 7)
for any access in that range, so the rule can fire. Traces of firmware that never touches the
alias are byte-identical to v1 (the other records of the probe are unchanged).

**Verdicts.**
- `S_read` is evaluated at `o1_read_return` only. A read is *accepted* iff the copy-out buffer's
  crc is valid [A]; it is *exposed* iff accepted and `count = tail - head (u32) > 16` or its
  `seq` is not previous accepted `seq + 1`. A crc-rejected read is not exposed and does not
  become the reference for the next read.
- The ring part of `S_state` is invariants 1-3 (proposal 4.1) over the ring image at the first
  checkpoint after `t3` and at the horizon, ANDed with the P5 owner predicate.
- Labels (`derive_labels`) are asserted only when the predicates they need are known.

**ADR-004b (optional, not a gate).** The QEMU 9.2.0 value-trace route stays a possible speed-up;
its freeze steps and the CAL-STREX / CAL-ORDER cases are unchanged (proposal 5.1). Nothing in
this ADR depends on it.

## Not yet established (do not read as verified)
- No firmware contains the markers or O1 yet (`f10m`, calibration firmware). The Pass-2 driver
  is tested against a fake gdbstub that mimics FACT-RSP, and the alias rule against a real
  QEMU run of a hand-written probe, but `run_two_pass` has **not** run on QEMU with markers.
- The crc algorithm, the Ring/Rec field offsets, `copyout_sp_off` and the marker symbols come
  from `OracleSpec` and have no defaults. Rust may reorder `Ring` fields; the offsets must be
  measured on the firmware.
- [A] "accepted = crc-valid copy-out buffer" and "markers are straight-line instructions" need
  calibration cases in V3'.
- `eps`, the per-marker-kind shift spread and the observed invalid rate are V3' measurements.
- `R` is still the P5 proxy; `S_iso`, `D_out`, `M_dl` stay None until golden frames exist (E1).

## Consequences
- At least 2x the QEMU runs of a one-pass design.
- `oracle/` still never reads heartbeat counters or target logs: inputs are RAM reads, the
  memtrace log, the UART/GPIO stream and icount.

## Amendment 1 (V3', measured on the `calib` firmware)

Status: findings recorded, **no decision taken**. The decisions below are the user's.

**1. A debugger stop advances the kernel tick (FACT-TICKSTOP).** Every stop followed by a resume
adds one tick (1 ms of kernel time) to Hopter's `TICKS`; the ~188 instructions of FACT-RSP (5)
are the spurious SysTick handler run, not the size of the perturbation. Consequences: sleeps
expire early in Pass 2 (a 5-tick window collapsed to about 1 tick), and Pass 2 differs from
Pass 1 in behaviour, not only in icount. The "identical stop schedule" rule is therefore what
makes Pass 2 comparable, and verdicts are only valid for the Pass-2 execution. Calibration
windows are counted in consumer progress, not ticks, for this reason.

**2. The sanity bound `188 x stops + epsilon` is not predictive.** On the golden pair the
residual (Pass-2 icount minus Pass-1 icount minus 188 x stops before the hit) is exactly 188 at
the first hit (before any marker stop), then jumps by about 36k at the second read and grows by
about 10k per consumer period, reaching about 70k at the fifth; across the matrix it reaches
about 104k and differs between cells. With epsilon fixed from the golden pair (70,288), 72 of 96
matrix cells leave the bound (`pilot/V3p_calibration.md`). Fitting epsilon to the matrix would
give a 0% invalid rate by construction, with slack equal to about 550 stops of 188 instructions. **Decision needed:** replace the
icount sanity bound by checks that do discriminate (marker hit counts and order, and Pass-2
repeatability: the golden Pass-2 trace is byte-identical over repeated runs), or accept a large
epsilon and say so.

**3. Which read paths can be flagged.** The reader's crc covers seq and payload, so a torn slot
word (seq, payload, crc) makes the reader reject the read: nothing is accepted, so nothing can be
exposed. Only a torn `tail` produces an accepted read that breaks an invariant. The V3'
criterion "double reader: exactly 1 violation and 1 valid read" therefore holds for `tail` cells
only. The oracle agrees with an independent reference model on every read of every cell.
**Decision needed:** either define the Rec crc so that some slot tears are accepted (for example
crc over payload only, which makes a torn `seq` accepted and exposed), or restrict the criterion
to the cells where an accepted torn read can exist.

**4. CAL-SWITCH under the literal 5.4 ranges fails (FACT-CTXSTORE).** The store to
`CUR_TASK_CTXT_PTR` is executed by `update_cur_task`, called from `pendsv_handler`, called from
`PendSV`; neither is in the three handler symbols. Between the store and the PendSV exception
return there are 51 non-kernel events per switch (867 over 17 switches). Adding the `hopter::interrupt::*_handler`
functions and the function that executes the store gives zero. **Decision needed:** amend 5.4 to
define kernel code that way (or as the dynamic extent of the exception).

**5. The proposal lists S_state among the predicates that do not depend on a marker value, but
its definition includes a ring read at the first checkpoint after t3.** The determinism check
compares the horizon part only.
