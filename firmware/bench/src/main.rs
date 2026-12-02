//! Scanner benchmark (proposal 7.2, gate R). Every function below has a known panic-site
//! inventory, written next to it as `PPE-SITE <class> <n>` (n sites of that class in the function
//! at source level; inlining and optimisation may change the compiled counts, which is what
//! proposal 7.3 measures). Gate R compares the scanner with the counts in the same compilation's
//! assembly, not with these annotations.
#![no_std]
#![no_main]
#![feature(lang_items)]

use core::hint::black_box;
use core::panic::PanicInfo;

// Not inlined, so explicit panics keep a visible `bl rust_begin_unwind` (proposal 3.1, class X).
#[panic_handler]
#[inline(never)]
fn on_panic(_: &PanicInfo) -> ! {
    bench_side_effect(0xdead);
    loop {}
}

// Satisfies the linker for split-stack objects, as Hopter does (segmented_stack.rs:662-667); it
// is never called.
core::arch::global_asm!(
    ".section .text.__morestack_non_split,\"ax\"",
    ".thumb_func",
    ".global __morestack_non_split",
    "__morestack_non_split:",
    "udf #255",
);

// Hand-written, because LLVM never emits these two shapes for no-return panics on this toolchain
// (it predicates the return and falls through into the call, and calls instead of tail-calling):
// PPE-SITE X 1: `beq` guards a `b.w` tail call into the panic handler (proposal 7.1 item 3)
// PPE-SITE X 1: a call predicated by an `it` block (Lemma 1, caveat 3); dec = the `it`
core::arch::global_asm!(
    ".section .text.bench_asm_tail,\"ax\"",
    ".thumb_func",
    ".global bench_asm_tail",
    ".type bench_asm_tail,%function",
    "bench_asm_tail:",
    "cmp r0, #0",
    "beq 1f",
    "b.w rust_begin_unwind",
    "1:",
    "bx lr",
    ".size bench_asm_tail, .-bench_asm_tail",
    ".section .text.bench_asm_it_call,\"ax\"",
    ".thumb_func",
    ".global bench_asm_it_call",
    ".type bench_asm_it_call,%function",
    "bench_asm_it_call:",
    "cmp r0, #0",
    "it ne",
    "blne rust_begin_unwind",
    "bx lr",
    ".size bench_asm_it_call, .-bench_asm_it_call",
);

extern "C" {
    fn bench_asm_tail(x: u32);
    fn bench_asm_it_call(x: u32);
}

#[lang = "eh_personality"]
extern "C" fn eh_personality() {}

#[repr(C)]
pub struct VectorTable {
    sp: u32,
    reset: extern "C" fn() -> !,
}
unsafe impl Sync for VectorTable {}

#[used]
#[link_section = ".vector_table"]
static VECTORS: VectorTable = VectorTable { sp: 0x2002_0000, reset: Reset };

/// Nested callee for the drop handler and the it-block case; never inlined, never panics.
#[inline(never)]
#[no_mangle]
pub extern "C" fn bench_side_effect(v: u32) {
    unsafe { core::ptr::write_volatile(0x2001_fff0 as *mut u32, v) }
}

// PPE-SITE E 1: slice bounds check (panic_bounds_check)
#[inline(never)]
#[no_mangle]
pub extern "C" fn bench_bounds(a: &[u32], i: usize) -> u32 {
    a[i]
}

// PPE-SITE E 1: Option::unwrap (core::option::unwrap_failed)
#[inline(never)]
#[no_mangle]
pub extern "C" fn bench_unwrap(o: Option<u32>) -> u32 {
    o.unwrap()
}

// PPE-SITE X 1: explicit panic! (core::panicking::panic_fmt / panic)
#[inline(never)]
#[no_mangle]
pub extern "C" fn bench_explicit(x: u32) -> u32 {
    if x == 7 {
        panic!("seven");
    }
    x + 1
}

pub struct Guard(u32);

impl Drop for Guard {
    #[inline(never)]
    fn drop(&mut self) {
        bench_side_effect(self.0);
        bench_side_effect(self.0 + 1);
    }
}

pub struct Pair(Guard, Guard);

// PPE-SITE E 1: a guarded index while a Pair is live. drop_in_place::<Pair> is a drop handler
// with nested calls (Guard::drop twice): PPE-SITE Pd 1 (its prologue ends in svc 254), D flag.
#[inline(never)]
#[no_mangle]
pub extern "C" fn bench_drop(a: &[u32], i: usize) -> u32 {
    let _g = Pair(Guard(i as u32), Guard(1));
    a[i]
}

// PPE-SITE E 1 per instantiation: one generic function monomorphised twice (u8 and u32)
#[inline(never)]
pub fn bench_generic<T: Copy + Into<u32>>(a: &[T], i: usize) -> u32 {
    a[i].into()
}

// folded into two callers: each caller gets its own E site (Lemma 1, caveat 2)
#[inline(always)]
fn checked(a: &[u32], i: usize) -> u32 {
    a[i]
}

// PPE-SITE E 1
#[inline(never)]
#[no_mangle]
pub extern "C" fn bench_fold_a(a: &[u32], i: usize) -> u32 {
    checked(a, i)
}

// PPE-SITE E 1
#[inline(never)]
#[no_mangle]
pub extern "C" fn bench_fold_b(a: &[u32], i: usize) -> u32 {
    checked(a, i) + 1
}

// PPE-SITE E 1: a panic reached by tail call (b.w) when the compiler emits no frame
#[inline(never)]
#[no_mangle]
pub extern "C" fn bench_tail(o: Option<u32>) -> u32 {
    match o {
        Some(v) => v,
        None => core::option::Option::<u32>::None.expect("tail"),
    }
}

// PPE-SITE E 1: a guard whose panic call the compiler may predicate in a Thumb-2 `it` block
#[inline(never)]
#[no_mangle]
pub extern "C" fn bench_it(x: u32, y: u32) -> u32 {
    if x > y {
        panic!("it");
    }
    x
}

#[no_mangle]
pub extern "C" fn Reset() -> ! {
    let a = black_box([1u32, 2, 3, 4]);
    let b8 = black_box([1u8, 2, 3, 4]);
    let b32 = black_box([5u32, 6, 7, 8]);
    let mut s = bench_bounds(&a, black_box(1));
    s += bench_unwrap(black_box(Some(3)));
    s += bench_explicit(black_box(1));
    s += bench_drop(&a, black_box(2));
    s += bench_generic(&b8, black_box(1)) + bench_generic(&b32, black_box(2));
    s += bench_fold_a(&a, black_box(0)) + bench_fold_b(&a, black_box(3));
    s += bench_tail(black_box(Some(1))) + bench_it(black_box(1), black_box(2));
    unsafe {
        bench_asm_tail(black_box(0));
        bench_asm_it_call(black_box(0));
    }
    black_box(s);
    // semihosting SYS_EXIT (FACT-EXIT): r0 = 0x18, r1 = ADP_Stopped_ApplicationExit
    unsafe { core::arch::asm!("bkpt 0xab", in("r0") 0x18u32, in("r1") 0x20026u32) };
    loop {}
}
