//! V3' calibration firmware (proposal 5.5): O1 = lock-protected SPSC ring (proposal 4.1), the
//! production read function with its markers, and a calibration task that writes a torn word
//! into a chosen O1 field, holds it, then repairs it.
//!
//! One ELF serves every calibration cell: the cell is a `CalParams` value that the host patches
//! into the ELF image (`CAL_PARAMS`, read-only data) before launch, so no breakpoint, no gdb
//! write and no extra stop is needed to configure a run.
//!
//! Marker symbols (plain `nop; bx lr` leaves; the oracle breaks on / logs their PCs):
//!   o1_read_entry   start of `read_o1`
//!   o1_read_return  end of `read_o1`, r0 = address of the copy-out buffer (on the stack)
//!   o1_ckpt         once per consumer period
//!   calib_corrupt   right after the torn word is stored
//!   calib_repair    right before the word is repaired
#![no_std]
#![no_main]

#[cfg(all(feature = "qemu", feature = "board"))]
compile_error!("features `qemu` and `board` are mutually exclusive");
#[cfg(not(any(feature = "qemu", feature = "board")))]
compile_error!("exactly one of `qemu` / `board` is required");

extern crate alloc;

use core::ptr::{addr_of_mut, read_volatile, write_volatile};
use core::sync::atomic::{AtomicU32, Ordering};
use hopter::{
    debug::semihosting::{self, dbg_println}, // FACT-MAIN
    sync::Mutex,                             // FACT-MTX
    task::{self, main},                      // FACT-TB
    time::sleep_ms,                          // FACT-MAIN
};

const N_SLOTS: usize = 16;
const PERIOD_MS: u32 = 2;
const N_PERIODS: u32 = 5; // longest cell (long window, double reader): corrupt after 1, repair after 3, read after the repair in iteration 3
// Smaller = higher priority (FACT-TB): the calibration task preempts the consumer.
const PRIO_CALIB: u8 = 4; // FACT-TB
const PRIO_CONSUMER: u8 = 5; // FACT-TB
/// head and tail start here so the counters are free-running u32 values, and so the host can
/// find the Ring inside the `Mutex<Ring>` image by this pair.
const START: u32 = 0xC0DE_0000;
/// A window stays open for this many consumer iterations: one ("short") or two ("long"). It is
/// counted in consumer progress, not in ticks: every debugger stop advances the kernel tick
/// (FACT-TICKSTOP), so a tick-based window would shrink in Pass 2. A short window starts
/// mid-period and ends after the next read, so it is shorter than one consumer period and holds
/// exactly one read; a long window holds two and is longer than one period.
const SHORT_PERIODS: u32 = 1;
const LONG_PERIODS: u32 = 2;

// ---- calibration parameters (patched into the image by the host) ----

pub const MODE_GOLDEN: u32 = 0; // no corruption
pub const MODE_CONSUMER: u32 = 1;
pub const MODE_REPLACEMENT: u32 = 2;
pub const MODE_NONE: u32 = 3; // state-only control: nobody reads inside the window
pub const MODE_DOUBLE: u32 = 4; // one read inside the window, one after the repair
pub const FIELD_TAIL: u32 = 0;
pub const FIELD_SEQ: u32 = 1;
pub const FIELD_PAYLOAD: u32 = 2;
pub const FIELD_CRC: u32 = 3;

#[repr(C)]
pub struct CalParams {
    pub mode: u32,
    pub field: u32,
    pub width: u32,       // 1, 2 or 4 bytes
    pub long_window: u32, // 0 = short, 1 = long
    pub corrupt_after: u32, // consumer periods completed before the corruption
}

/// Read-only data, patched in the ELF file by the host (host/ppe/oracle/calib_params.py).
#[no_mangle]
pub static CAL_PARAMS: CalParams = CalParams {
    mode: MODE_GOLDEN,
    field: FIELD_TAIL,
    width: 4,
    long_window: 0,
    corrupt_after: 1,
};

fn param(f: impl Fn(&CalParams) -> &u32) -> u32 {
    // volatile so the patched value is read, not the compile-time initializer
    unsafe { read_volatile(f(&CAL_PARAMS)) }
}

// ---- O1 (proposal 4.1) ----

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

fn push(r: &mut Ring, seq: u32) {
    let mut rec = Rec { seq, payload: [seq * 0x11, seq * 0x13, seq * 0x17, seq * 0x19], crc: 0 };
    rec.crc = crc_of(&rec);
    r.slots[(r.tail as usize) & (N_SLOTS - 1)] = rec;
    r.tail = r.tail.wrapping_add(1);
}

// ---- markers ----

core::arch::global_asm!(
    ".syntax unified",
    ".thumb",
    ".section .text.calib_markers,\"ax\",%progbits",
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
    ".global calib_corrupt",
    ".thumb_func",
    ".type calib_corrupt, %function",
    "calib_corrupt:",
    "nop",
    "bx lr",
    ".size calib_corrupt, . - calib_corrupt",
    ".global calib_repair",
    ".thumb_func",
    ".type calib_repair, %function",
    "calib_repair:",
    "nop",
    "bx lr",
    ".size calib_repair, . - calib_repair",
);

extern "C" {
    fn o1_read_entry();
    fn o1_read_return(copyout: *const Rec);
    fn o1_ckpt();
    fn calib_corrupt();
    fn calib_repair();
}

// ---- the production read function (shared by consumer and replacement) ----

/// Reader, under the lock: read slot `head & 15` into a local copy-out buffer, check the crc,
/// advance `head` if it matched, and return through `o1_read_return`. The marker fires on every
/// path that copied a slot, accepted or not: the oracle judges acceptance from the buffer.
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

// ---- tasks ----

static CAL_TICKS: AtomicU32 = AtomicU32::new(0); // consumer periods completed
static CAL_WINDOW: AtomicU32 = AtomicU32::new(0); // 1 while the torn word is in place
static CAL_PANIC: AtomicU32 = AtomicU32::new(0); // replacement mode: the reader must panic
static CAL_IN_READS: AtomicU32 = AtomicU32::new(0); // double mode: reads taken inside the window
static CAL_AFTER_READS: AtomicU32 = AtomicU32::new(0); // double mode: reads taken after the repair
static CAL_REPAIRED: AtomicU32 = AtomicU32::new(0);
static CAL_DONE: AtomicU32 = AtomicU32::new(0);

/// Consumer, and in replacement mode the restartable reader whose replacement reads inside the
/// window. State lives in statics, so a replacement continues where the original stopped.
fn consumer() {
    let mode = param(|p| &p.mode);
    while CAL_TICKS.load(Ordering::SeqCst) < N_PERIODS {
        if mode == MODE_REPLACEMENT && CAL_PANIC.swap(0, Ordering::SeqCst) == 1 {
            panic!("calib: reader panic inside the window");
        }
        let open = CAL_WINDOW.load(Ordering::SeqCst) == 1;
        let repaired = CAL_REPAIRED.load(Ordering::SeqCst) == 1;
        let read = match mode {
            MODE_DOUBLE => {
                if open {
                    CAL_IN_READS.fetch_add(1, Ordering::SeqCst) == 0
                } else if repaired {
                    CAL_AFTER_READS.fetch_add(1, Ordering::SeqCst) == 0
                } else {
                    false
                }
            }
            MODE_NONE => !open,
            _ => true,
        };
        if read {
            let _ = read_o1();
        }
        unsafe { o1_ckpt() };
        CAL_TICKS.fetch_add(1, Ordering::SeqCst);
        let _ = sleep_ms(PERIOD_MS); // FACT-MAIN
    }
    loop {
        let _ = sleep_ms(1000); // FACT-MAIN
    }
}

/// Address of the first byte of the chosen field in the slot that the reader takes next.
fn field_ptr(g: &mut Ring, field: u32) -> *mut u32 {
    let slot = (g.head as usize) & (N_SLOTS - 1);
    match field {
        FIELD_TAIL => addr_of_mut!(g.tail),
        FIELD_SEQ => addr_of_mut!(g.slots[slot].seq),
        FIELD_PAYLOAD => addr_of_mut!(g.slots[slot].payload[0]),
        _ => addr_of_mut!(g.slots[slot].crc),
    }
}

/// Calibration task: after `corrupt_after` consumer periods, store `width` bytes of the inverted
/// field value (a torn word), hold it, repair it with one full-word store.
fn calibrator() {
    let mode = param(|p| &p.mode);
    if mode != MODE_GOLDEN {
        let field = param(|p| &p.field);
        let width = param(|p| &p.width) as usize;
        while CAL_TICKS.load(Ordering::SeqCst) < param(|p| &p.corrupt_after) {
            let _ = sleep_ms(1); // FACT-MAIN
        }
        let long = param(|p| &p.long_window) == 1;
        if !long {
            let _ = sleep_ms(1); // FACT-MAIN: start mid-period
        }
        let (word, old) = {
            let mut g = O1.lock(); // FACT-MTX
            let p = field_ptr(&mut g, field);
            let old = unsafe { read_volatile(p) };
            let bytes = p as *mut u8;
            for i in 0..width {
                unsafe { write_volatile(bytes.add(i), (old >> (8 * i)) as u8 ^ 0xFF) };
            }
            (p as usize, old)
        };
        CAL_WINDOW.store(1, Ordering::SeqCst);
        if mode == MODE_REPLACEMENT {
            CAL_PANIC.store(1, Ordering::SeqCst);
        }
        unsafe { calib_corrupt() };
        let until = CAL_TICKS.load(Ordering::SeqCst) + if long { LONG_PERIODS } else { SHORT_PERIODS };
        while CAL_TICKS.load(Ordering::SeqCst) < until {
            let _ = sleep_ms(1); // FACT-MAIN
        }
        unsafe { calib_repair() };
        {
            let _g = O1.lock(); // FACT-MTX
            unsafe { write_volatile(word as *mut u32, old) };
        }
        CAL_WINDOW.store(0, Ordering::SeqCst);
        CAL_REPAIRED.store(1, Ordering::SeqCst);
    }
    CAL_DONE.store(1, Ordering::SeqCst);
    loop {
        let _ = sleep_ms(1000); // FACT-MAIN
    }
}

#[main]
fn main(_: cortex_m::Peripherals) {
    dbg_println!("PPE calib boot"); // FACT-MAIN
    {
        let mut g = O1.lock(); // FACT-MTX
        for seq in 1..=(N_SLOTS as u32) {
            push(&mut g, seq);
        }
    }
    let b = task::build().set_entry(consumer).set_priority(PRIO_CONSUMER); // FACT-TB
    #[cfg(feature = "B0")]
    let r = b.spawn(); // FACT-TB
    #[cfg(feature = "B1r")]
    let r = b.spawn_restartable_no_concur(); // FACT-B1R
    #[cfg(any(feature = "B1c", feature = "B2c"))]
    let r = b.spawn_restartable(); // FACT-B1R
    r.unwrap();
    task::build().set_entry(calibrator).set_priority(PRIO_CALIB).spawn().unwrap(); // FACT-TB
    while CAL_TICKS.load(Ordering::SeqCst) < N_PERIODS || CAL_DONE.load(Ordering::SeqCst) == 0 {
        let _ = sleep_ms(PERIOD_MS); // FACT-MAIN
    }
    dbg_println!("PPE calib done"); // FACT-MAIN
    #[cfg(feature = "qemu")]
    semihosting::terminate(true); // FACT-MAIN
    #[cfg(not(feature = "qemu"))]
    loop {}
}
