//! F10 minimal workload (Phase P1): low/medium/high tasks sharing one Mutex,
//! plus a controlled panic trigger. Everything that touches Hopter's task,
//! entry or Mutex API is gated on unverified FACTs and fails loudly.
#![no_std]
#![no_main]

#[cfg(all(feature = "qemu", feature = "board"))]
compile_error!("features `qemu` and `board` are mutually exclusive");
#[cfg(not(any(feature = "qemu", feature = "board")))]
compile_error!("exactly one of `qemu` / `board` is required");

compile_error!("needs FACT-TB");
compile_error!("needs FACT-MAIN");
compile_error!("needs FACT-MTX");

// Planned shape, to be written once the FACTs above are verified:
//   main: spawn LOW(prio 3), MED(prio 2), HIGH(prio 1) sharing MUTEX;
//         S spawn mode by feature: B0 -> spawn(), B1r -> spawn_restartable_no_concur()
//         (FACT-B1R), B1c/B2c -> spawn_restartable() (FACT-B1R).
//   trigger: PANIC_REQ static written by host over GDB/MMIO; task panics when set.
//   baseline: fixed number of periods, then semihosting terminate(true).
