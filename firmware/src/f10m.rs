//! f10m (proposal 4): the multi-object F10 workload of E1. O1 = lock-protected SPSC ring (4.1);
//! S (producer, prio 4, restart mode per config) updates it, C (consumer, prio 5) reads one record
//! per period through the marked reader and emits a frame, M (hog, prio 7, feature `hog`) burns
//! CPU and never touches O1. Feature `deep` runs S's update six call frames below its body.
//! `src/main.rs` is not touched: the f10 baseline ELFs stay byte-identical (proposal 4).
//!
//! Marker symbols (`nop; bx lr` leaves, as in calib.rs; the oracle logs or stops at their PCs):
//!   o1_read_entry / o1_read_return / o1_ckpt   reader entry, reader return, once per C period
//!   s_entry                                    start of S's body (the S' entry of 4.2)
//!   s_ckpt                                     once per S period (S's progress, for L_others)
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

const N_SLOTS: usize = 16;
const PERIODS: u32 = 20;
const PERIOD_MS: u32 = 5;
const PREFILL: u32 = 8; // the ring starts half full, so count classes empty/middle/full are reachable
// Smaller = higher priority (FACT-TB): S preempts C, C preempts the hog.
const PRIO_S: u8 = 4; // FACT-TB
const PRIO_C: u8 = 5; // FACT-TB
const START: u32 = 0xC0DE_0000; // free-running counters start away from 0 (proposal 4.1)

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Rec {
    seq: u32,
    payload: [u32; 4],
    crc: u32,
}

#[repr(C)]
pub struct Ring {
    head: u32,
    tail: u32,
    slots: [Rec; N_SLOTS],
}

const EMPTY: Rec = Rec { seq: 0, payload: [0; 4], crc: 0 };

#[no_mangle]
static O1: Mutex<Ring> = Mutex::new(Ring { head: START, tail: START, slots: [EMPTY; N_SLOTS] }); // FACT-MTX

/// CRC-32 (reflected, poly 0xEDB88320, as zlib.crc32) over seq and the payload, little endian.
fn crc_of(r: &Rec) -> u32 {
    let mut c = 0xFFFF_FFFFu32;
    for w in [r.seq, r.payload[0], r.payload[1], r.payload[2], r.payload[3]] {
        for b in w.to_le_bytes() {
            c ^= b as u32;
            for _ in 0..8 {
                c = if c & 1 != 0 { (c >> 1) ^ 0xEDB8_8320 } else { c >> 1 };
            }
        }
    }
    !c
}

/// Writer step: write the slot, write its crc, then advance `tail` (proposal 4.1). The producer
/// refuses to push at 16.
#[cfg(not(feature = "seeded-bug-1"))] #[inline(never)]
fn push(r: &mut Ring, seq: u32) -> bool {
    if r.tail.wrapping_sub(r.head) >= N_SLOTS as u32 {
        return false;
    }
    let mut rec = Rec { seq, payload: [seq * 0x11, seq * 0x13, seq * 0x17, seq * 0x19], crc: 0 };
    rec.crc = crc_of(&rec);
    r.slots[(r.tail as usize) & (N_SLOTS - 1)] = rec;
    r.tail = r.tail.wrapping_add(1);
    true
}

core::arch::global_asm!(
    ".syntax unified",
    ".thumb",
    ".section .text.f10m_markers,\"ax\",%progbits",
    ".global o1_read_entry",
    ".thumb_func",
    ".type o1_read_entry, %function",
    "o1_read_entry:",
    "nop",
    "bx lr",
    ".size o1_read_entry, . - o1_read_entry",
    ".global o1_read_return",
    ".thumb_func",
    ".type o1_read_return, %function",
    "o1_read_return:",
    "nop",
    "bx lr",
    ".size o1_read_return, . - o1_read_return",
    ".global o1_ckpt",
    ".thumb_func",
    ".type o1_ckpt, %function",
    "o1_ckpt:",
    "nop",
    "bx lr",
    ".size o1_ckpt, . - o1_ckpt",
    ".global s_ckpt",
    ".thumb_func",
    ".type s_ckpt, %function",
    "s_ckpt:",
    "nop",
    "bx lr",
    ".size s_ckpt, . - s_ckpt",
    ".global s_entry",
    ".thumb_func",
    ".type s_entry, %function",
    "s_entry:",
    "nop",
    "bx lr",
    ".size s_entry, . - s_entry",
);

extern "C" {
    fn o1_read_entry();
    fn o1_read_return(copyout: *const Rec);
    fn o1_ckpt();
    fn s_entry();
    fn s_ckpt();
}

/// Reader, under the lock: read slot `head & 15` into a local copy-out buffer, check the crc,
/// advance `head` if it matched, and return through `o1_read_return` (proposal 4.1).
#[inline(never)]
fn read_o1() -> Option<Rec> {
    unsafe { o1_read_entry() };
    let mut g = O1.lock(); // FACT-MTX
    let head = g.head;
    if g.tail == head {
        return None;
    }
    let mut buf = g.slots[(head as usize) & (N_SLOTS - 1)];
    let ok = crc_of(&buf) == buf.crc;
    if ok {
        g.head = head.wrapping_add(1);
    }
    unsafe { o1_read_return(core::hint::black_box(&mut buf) as *const Rec) };
    drop(g);
    if ok {
        Some(buf)
    } else {
        None
    }
}

// Progress lives in statics: a restarted S continues where the failed one stopped, and the host
// never reads these as evidence (the oracle uses RAM snapshots and the trace only).
static S_NEXT: AtomicU32 = AtomicU32::new(PREFILL + 1); // next sequence number to produce
static S_ITER: AtomicU32 = AtomicU32::new(0); // completed S periods
static S_DONE: AtomicU32 = AtomicU32::new(0);
static C_DONE: AtomicU32 = AtomicU32::new(0);

/// The update under the lock. With `deep` it runs six call frames below `s_body`, keeping the
/// guard held across all of them.
#[cfg(not(feature = "deep"))]
#[inline(always)]
fn update(r: &mut Ring, seq: u32) -> bool {
    push(r, seq)
}

#[cfg(feature = "deep")]
use deep::update;

#[cfg(feature = "deep")]
mod deep {
    use super::{push, Ring};
    macro_rules! frame {
        ($name:ident, $next:ident) => {
            #[inline(never)]
            fn $name(r: &mut Ring, seq: u32) -> bool {
                let pad = [0u8; 16];
                let ok = $next(r, seq);
                core::hint::black_box(&pad);
                ok
            }
        };
    }
    frame!(f1, f2);
    frame!(f2, f3);
    frame!(f3, f4);
    frame!(f4, f5);
    frame!(f5, f6);
    #[inline(never)]
    fn f6(r: &mut Ring, seq: u32) -> bool {
        let pad = [0u8; 16];
        let ok = push(r, seq);
        core::hint::black_box(&pad);
        ok
    }
    #[inline(never)]
    pub fn update(r: &mut Ring, seq: u32) -> bool {
        f1(r, seq)
    }
}

fn s_body() {
    unsafe { s_entry() };
    // exactly PERIODS iterations whatever the ring does, so the marker counts do not depend on
    // when a debugger stop advanced the tick (proposal 5.1, integrity rule a)
    while S_ITER.load(Ordering::SeqCst) < PERIODS {
        let seq = S_NEXT.load(Ordering::SeqCst);
        {
            #[cfg(feature = "seeded-bug-1")] let mut rb = seeded::Rollback(core::ptr::null_mut()); let mut g = O1.lock(); #[cfg(feature = "seeded-bug-1")] { rb.0 = &mut g.tail as *mut u32; } // FACT-MTX
            if update(&mut g, seq) {
                S_NEXT.store(seq + 1, Ordering::SeqCst);
            }
        }
        unsafe { s_ckpt() };
        S_ITER.fetch_add(1, Ordering::SeqCst);
        let _ = sleep_ms(PERIOD_MS); // FACT-MAIN
    }
    S_DONE.store(1, Ordering::SeqCst);
    loop {
        let _ = sleep_ms(1000); // FACT-MAIN
    }
}

/// Consumer: one marked read per period, then a frame `(seq, digest, crc)` on the semihosting
/// console (the oracle's UART stream), then the checkpoint marker.
fn c_body() {
    for _ in 0..PERIODS {
        if let Some(rec) = read_o1() {
            let digest = rec.payload.iter().fold(0u32, |a, w| a ^ w);
            dbg_println!("F {} {:08x} {:08x}", rec.seq, digest, rec.crc); // FACT-MAIN
        }
        unsafe { o1_ckpt() };
        let _ = sleep_ms(PERIOD_MS); // FACT-MAIN
    }
    C_DONE.store(1, Ordering::SeqCst);
    loop {
        let _ = sleep_ms(1000); // FACT-MAIN
    }
}

#[cfg(feature = "hog")]
const PRIO_HOG: u8 = 7; // FACT-TB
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

#[main]
fn main(_: cortex_m::Peripherals) {
    dbg_println!("PPE f10m boot"); // FACT-MAIN
    {
        let mut g = O1.lock(); // FACT-MTX
        for seq in 1..=PREFILL {
            push(&mut g, seq);
        }
    }
    let b = task::build().set_entry(s_body).set_priority(PRIO_S); // FACT-TB
    #[cfg(feature = "B0")]
    let r = b.spawn(); // FACT-TB
    #[cfg(feature = "B1r")]
    let r = b.spawn_restartable_no_concur(); // FACT-B1R
    #[cfg(any(feature = "B1c", feature = "B2c"))]
    let r = b.spawn_restartable(); // FACT-B1R
    r.unwrap();
    task::build().set_entry(c_body).set_priority(PRIO_C).spawn().unwrap(); // FACT-TB
    #[cfg(feature = "hog")]
    task::build().set_entry(hog).set_priority(PRIO_HOG).spawn().unwrap(); // FACT-TB
    while S_DONE.load(Ordering::SeqCst) == 0 || C_DONE.load(Ordering::SeqCst) == 0 {
        let _ = sleep_ms(PERIOD_MS); // FACT-MAIN
    }
    dbg_println!("PPE f10m done"); // FACT-MAIN
    #[cfg(feature = "qemu")]
    semihosting::terminate(true); // FACT-MAIN
    #[cfg(not(feature = "qemu"))]
    loop {}
}

// ---- V8-lite seeded bug 1 (proposal 8.1). Appended after every other item, and the two hooks
// above stay on their original lines, so the panic locations and bytes of the twelve unseeded
// f10m ELFs do not change.
#[cfg(feature = "seeded-bug-1")]
use seeded::push;

/// Seeded bug 1: the writer publishes `tail` before it writes the slot, and the rollback guard of
/// `s_body` is declared before the `MutexGuard`, so on a panic between the publish and the write
/// the mutex is dropped first and `tail` is rolled back after, without the lock. The record is
/// built in a separate frame (`make_rec`) so a panic point lies inside that window. C can read in
/// it only where the faulted S is demoted (B0, B1c; FACT-UNWPRIO).
// FACT-V8SEED
#[cfg(feature = "seeded-bug-1")]
mod seeded {
    use super::{crc_of, Rec, Ring, N_SLOTS};
    use core::sync::atomic::{AtomicU32, Ordering};

    /// 1 between the publish of `tail` and the write of its slot.
    static PUBLISHED: AtomicU32 = AtomicU32::new(0);

    #[inline(never)]
    pub fn push(r: &mut Ring, seq: u32) -> bool {
        if r.tail.wrapping_sub(r.head) >= N_SLOTS as u32 {
            return false;
        }
        let at = r.tail;
        r.tail = r.tail.wrapping_add(1); // publish first: the bug
        PUBLISHED.store(1, Ordering::SeqCst);
        let rec = make_rec(seq);
        r.slots[(at as usize) & (N_SLOTS - 1)] = rec;
        PUBLISHED.store(0, Ordering::SeqCst);
        true
    }

    #[inline(never)]
    fn make_rec(seq: u32) -> Rec {
        let mut rec = Rec { seq, payload: [seq * 0x11, seq * 0x13, seq * 0x17, seq * 0x19], crc: 0 };
        rec.crc = crc_of(core::hint::black_box(&rec));
        rec
    }

    /// Rolls `tail` back if a push published it and did not finish. Declared before the mutex
    /// guard in `s_body`, so it is dropped after the guard: the rollback runs without the lock.
    pub struct Rollback(pub *mut u32);

    impl Drop for Rollback {
        fn drop(&mut self) {
            if !self.0.is_null() && PUBLISHED.swap(0, Ordering::SeqCst) == 1 {
                unsafe { *self.0 = (*self.0).wrapping_sub(1) };
            }
        }
    }
}
