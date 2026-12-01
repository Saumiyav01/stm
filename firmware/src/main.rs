//! F10 minimal workload (Phase P1): HIGH/MED/LOW tasks sharing one Mutex and a
//! controlled panic trigger (`PPE_PANIC_REQ`, written by the host over GDB/MMIO).
//! Baseline cycle: each task does PERIODS lock/increment/sleep cycles, then the
//! main task ends the run via semihosting.
#![no_std]
#![no_main]

#[cfg(all(feature = "qemu", feature = "board"))]
compile_error!("features `qemu` and `board` are mutually exclusive");
#[cfg(not(any(feature = "qemu", feature = "board")))]
compile_error!("exactly one of `qemu` / `board` is required");

extern crate alloc;

use core::sync::atomic::{AtomicU32, Ordering};
use hopter::{
    debug::semihosting::{self, dbg_println}, // FACT-MAIN
    sync::Mutex,                             // FACT-MTX
    task::{self, main},                      // FACT-TB
    time::sleep_ms,                          // FACT-MAIN
};

const PERIODS: u32 = 20;
const PERIOD_MS: u32 = 5;
// Smaller = higher priority; armv7em range 0..15, main task = 0 (FACT-TB).
const PRIO_HIGH: u8 = 4; // FACT-TB
const PRIO_MED: u8 = 6; // FACT-TB
const PRIO_LOW: u8 = 8; // FACT-TB

/// Shared object protected by Hopter's Mutex.
#[no_mangle]
static SHARED: Mutex<u32> = Mutex::new(0); // FACT-MTX
/// Host writes a task tag here to make that task panic (1=HIGH, 2=MED, 3=LOW).
#[no_mangle]
pub static PPE_PANIC_REQ: AtomicU32 = AtomicU32::new(0);
#[no_mangle]
pub static PPE_DONE: AtomicU32 = AtomicU32::new(0);

fn body(tag: u32) {
    for _ in 0..PERIODS {
        if PPE_PANIC_REQ.load(Ordering::SeqCst) == tag {
            PPE_PANIC_REQ.store(0, Ordering::SeqCst);
            panic!("ppe controlled panic");
        }
        {
            let mut g = SHARED.lock(); // FACT-MTX
            bump(&mut g);
        }
        let _ = sleep_ms(PERIOD_MS); // FACT-MAIN
    }
    PPE_DONE.fetch_add(1, Ordering::SeqCst);
    loop {
        let _ = sleep_ms(1000); // FACT-MAIN
    }
}

fn high() {
    body(1)
}
fn med() {
    body(2)
}
fn low() {
    body(3)
}

/// Spawn mode depends on the experiment config.
macro_rules! spawn_task {
    ($f:ident, $prio:expr) => {{
        let b = task::build().set_entry($f).set_priority($prio); // FACT-TB
        #[cfg(feature = "B0")]
        let r = b.spawn(); // FACT-TB
        #[cfg(feature = "B1r")]
        let r = b.spawn_restartable_no_concur(); // FACT-B1R
        #[cfg(any(feature = "B1c", feature = "B2c"))]
        let r = b.spawn_restartable(); // FACT-B1R
        r.unwrap();
    }};
}

#[main]
fn main(_: cortex_m::Peripherals) {
    dbg_println!("PPE boot"); // FACT-MAIN
    spawn_task!(high, PRIO_HIGH);
    spawn_task!(med, PRIO_MED);
    spawn_task!(low, PRIO_LOW);
    #[cfg(feature = "hog")]
    task::build().set_entry(hog).set_priority(PRIO_HOG).spawn().unwrap(); // FACT-TB
    while PPE_DONE.load(Ordering::SeqCst) < 3 {
        let _ = sleep_ms(PERIOD_MS); // FACT-MAIN
    }
    let n = *SHARED.lock(); // FACT-MTX
    dbg_println!("PPE baseline done shared={}", n); // FACT-MAIN
    #[cfg(feature = "qemu")]
    semihosting::terminate(n == 3 * PERIODS); // FACT-MAIN
    #[cfg(not(feature = "qemu"))]
    loop {}
}

// ---- environment factors (appended, so no line above shifts and the baseline ELFs stay
// byte-identical: panic locations embed source line numbers) ----

/// The increment under the lock. With `deep` it runs six call frames below `body`, which keeps
/// holding the guard across all of them.
#[cfg(not(feature = "deep"))]
#[inline(always)]
fn bump(v: &mut u32) {
    *v += 1;
}

#[cfg(feature = "deep")]
use deep::bump;

#[cfg(feature = "deep")]
mod deep {
    /// One frame of the nested path. `black_box` after the call prevents a tail call and the
    /// local array gives every frame a stack frame of its own (and so a Hopter prologue).
    macro_rules! frame {
        ($name:ident, $next:ident) => {
            #[inline(never)]
            fn $name(v: &mut u32) {
                let pad = [0u8; 16];
                $next(v);
                core::hint::black_box(&pad);
            }
        };
    }

    frame!(f1, f2);
    frame!(f2, f3);
    frame!(f3, f4);
    frame!(f4, f5);
    frame!(f5, f6);

    #[inline(never)]
    fn f6(v: &mut u32) {
        let pad = [0u8; 16];
        *v += 1;
        core::hint::black_box(&pad);
    }

    #[inline(never)]
    pub fn bump(v: &mut u32) {
        f1(v);
    }
}

// Medium priority between MED and LOW (smaller = higher, FACT-TB). Never touches SHARED.
#[cfg(feature = "hog")]
const PRIO_HOG: u8 = 7; // FACT-TB
/// CPU burst per period (about 0.3 ms at 1 insn/ns under the icount clock), then it sleeps.
#[cfg(feature = "hog")]
const HOG_SPIN: u32 = 50_000;
#[cfg(feature = "hog")]
#[no_mangle]
pub static PPE_HOG_PROGRESS: AtomicU32 = AtomicU32::new(0);

#[cfg(feature = "hog")]
fn hog() {
    for _ in 0..PERIODS {
        for _ in 0..HOG_SPIN {
            PPE_HOG_PROGRESS.fetch_add(1, Ordering::Relaxed);
        }
        let _ = sleep_ms(PERIOD_MS); // FACT-MAIN
    }
    loop {
        let _ = sleep_ms(1000); // FACT-MAIN
    }
}
