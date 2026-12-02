//! V2' equivalence firmware (proposal 6): one task runs one panic site, either through its
//! natural trigger or, with the trigger disarmed, so the host can inject the same panic.
//!
//! The run is described by `EQ_PARAMS`, read-only data that the host patches into the ELF image
//! (as `CAL_PARAMS` in calib.rs), so a run needs no gdb write before launch. Classes: 1 = P
//! (stack overflow in an ordinary function, `set_stack_limit`), 2 = Pd (overflow inside drop
//! glue), 3 = X (explicit `panic!`), 4 = E (out-of-range index). The task holds `EQ_LOCK` across
//! the site, so the unwind has a live guard to release (proposal 6.1 field 5).
#![no_std]
#![no_main]

#[cfg(all(feature = "qemu", feature = "board"))]
compile_error!("features `qemu` and `board` are mutually exclusive");
#[cfg(not(any(feature = "qemu", feature = "board")))]
compile_error!("exactly one of `qemu` / `board` is required");

extern crate alloc;

mod equiv_sites;

use core::ptr::read_volatile;
use hopter::{
    debug::semihosting::{self, dbg_println}, // FACT-MAIN
    sync::Mutex,                             // FACT-MTX
    task::{self, main},                      // FACT-TB
    time::sleep_ms,                          // FACT-MAIN
};

pub const CLASS_P: u32 = 1;
pub const CLASS_PD: u32 = 2;
pub const CLASS_X: u32 = 3;
pub const CLASS_E: u32 = 4;
const PRIO_SITE: u8 = 4; // FACT-TB
const RUN_MS: u32 = 30;

#[repr(C)]
pub struct EqParams {
    pub class: u32,
    pub site: u32,
    pub arm: u32,       // 1 = the natural trigger fires (X: panic, E: index out of range)
    pub init_size: u32, // first stacklet size in bytes, 0 = default
    pub limit: u32,     // stack limit in bytes, 0 = none (P and Pd natural triggers)
    pub idx: u32,       // E: the index the site uses
}

/// Read-only data, patched in the ELF file by the host (host/ppe/inject/equiv_params.py).
#[no_mangle]
pub static EQ_PARAMS: EqParams = EqParams { class: 0, site: 0, arm: 0, init_size: 0, limit: 0, idx: 0 };

#[no_mangle]
static EQ_LOCK: Mutex<u32> = Mutex::new(0); // FACT-MTX

fn field(f: impl Fn(&EqParams) -> &u32) -> u32 {
    unsafe { read_volatile(f(&EQ_PARAMS)) } // volatile: the patched value, not the initializer
}
pub fn arm() -> u32 {
    field(|p| &p.arm)
}
pub fn idx() -> u32 {
    field(|p| &p.idx)
}

fn site_task() {
    let _guard = EQ_LOCK.lock(); // FACT-MTX: live guard across the site
    let site = field(|p| &p.site);
    match field(|p| &p.class) {
        CLASS_P => equiv_sites::call_p(site),
        CLASS_PD => equiv_sites::call_pd(site),
        CLASS_X => equiv_sites::call_x(site),
        CLASS_E => equiv_sites::call_e(site),
        _ => {}
    }
}

#[main]
fn main(_: cortex_m::Peripherals) {
    dbg_println!("PPE equiv boot"); // FACT-MAIN
    let mut b = task::build().set_entry(site_task).set_priority(PRIO_SITE); // FACT-TB
    if field(|p| &p.init_size) != 0 {
        b = b.set_stack_init_size(field(|p| &p.init_size) as usize); // FACT-STKLIM
    }
    if field(|p| &p.limit) != 0 {
        b = b.set_stack_limit(field(|p| &p.limit) as usize); // FACT-STKLIM
    }
    b.spawn().unwrap(); // FACT-TB
    let _ = sleep_ms(RUN_MS); // FACT-MAIN
    dbg_println!("PPE equiv done"); // FACT-MAIN
    #[cfg(feature = "qemu")]
    semihosting::terminate(true); // FACT-MAIN
    #[cfg(not(feature = "qemu"))]
    loop {}
}
