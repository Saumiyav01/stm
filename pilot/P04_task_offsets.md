# P4 — Task layout, gdbstub behaviour, injection outcomes

## Task / Mutex offsets (FACT-OFF)
Shipped ELFs have no DWARF (cargo's release profile passes `-C debuginfo=0` after our `-C debuginfo=2`). Method:
1. `cd firmware && CARGO_TARGET_DIR=<scratch>/dbgtarget CARGO_PROFILE_RELEASE_DEBUG=2 cargo build --release --features qemu,B0`. Its code image is NOT byte-identical to build/.../B0/f10.elf (`objcopy -O binary` + `cmp` differ at byte 771), so the layout is not asserted for the shipped ELF from DWARF alone.
2. `gdb-multiarch -batch -nx -ex "set language rust" -ex "ptype /o hopter::task::task_struct::Task" ...` and `ptype /o 'hopter::sync::mutex::GenericMutex<u32, (), ()>'`; output in scratch/P04_ptype_Task_Mutex.txt. Enumerator values: `readelf --debug-dump=info` (`DW_AT_const_value` 0..4 for TaskState; `DW_AT_discr_value` 0/1/2 for PriorityVariant).
3. Live check on the shipped ELFs (B0 and B1r) via the injector (`validation/test_V4_inject.py::test_snapshot_matches_task_layout`): at hits 1 and 3 of the `f10::body` prologue, `Task = *CUR_TASK_CTXT_PTR - 16`; `strong=weak=1` at Task-8/-4; priority bytes decode to 4 and 8; state = 3 (Running); flag bytes 0. A manual run also gave 6 at hit 2.

| field | offset | size |
|---|---|---|
| Task (total) | | 180 |
| ctxt (Spin<TaskCtxt>) | 12 | 116 (TaskCtxt at +16) |
| priority | 156 | 4 |
| id | 173 | 1 (always 255) |
| state | 174 | 1 |
| is_unwinding / has_restarted / concurrent_restartable | 175 / 176 / 177 | 1 each |
| ArcInner<Task>.data | 8 | |
| GenericMutex.owner (lock byte, ptr) | 0 (ptr at +4) | 8 |
| GenericMutex.poisoned | 28 | 1 |

Unverified: a non-null `owner` was never observed (SHARED is free at every stop); evidence is indirect: golden B0 trace has 123 stores to SHARED+4 (= 2 x 61 critical sections + 1, the +1 unexplained). Offsets hold for `SHARED`'s type only; Rust may lay out other `Mutex<T>` differently.

## gdbstub (FACT-RSP)
- Without `qSupported:xmlRegisters=arm` + a `qXfer:features:read:target.xml`, `p`/`P` return "" (`g` still works). Register XML: scratch/P04_arm_m_profile.xml (r0-r12, sp, lr, pc, xpsr regnum 25).
- `c` on a breakpoint address re-reports the stop. `s` executed the instruction but the plugin logged no SITE event for it and later counts shifted. Hence "hop" via a second breakpoint at the next instruction (S2: `bge.n .+8`, FACT-P01).
- Every stop costs an icount slot: the pending SysTick (188 instructions) runs before the resumed instruction. Observed: golden hit at insn 30105, injected first hit at 30293. Traces before the first stop are identical to golden; after it they are not. Point.n is the golden count; for k>1 the injected timeline is shifted.
- `Qqemu.sstep=0x1` was accepted but did not remove the divergence (kept out of the code).
- PC write `entry|1` (start_unwind_entry symbol value already has bit 0) reads back as the even address.

## Outcomes (S2 site f10::body, hits 1 and 3; horizon 30 s wall)
- B0 (non-restartable tasks): `start_unwind_entry`, `SVC 252`, `SVC 253` all fire; the run then never finishes (the killed task never counts toward PPE_DONE, main waits forever) => terminal `hang`.
- B1r: same three events, then the task restarts and the run exits 0 => terminal `none`. After injection the trigger fires again for the restarted task (3 extra SITE hits).
- Each uninjected or injected run takes 15-30 s wall because `-icount shift=0` runs ~6 MIPS (ADR-003). Earlier "0.14 s" in pilot/P03 was without -icount.

## Not done / limits
- Outcome predicates (s_state..., detected) and sigma fields guard_depth/unwind_depth/runnable_prios are None (schema relaxed): no oracle and no verified RAM locations yet. VVector (frames, landing pads, live drops) is not extracted; only regs, task flags/priority/state and mutex owner are snapshotted.
- Non-S2 sites (bl to a panic helper) never execute in a golden run, so they yield no points.
