# ADR-001: QEMU target is netduinoplus2; physical validation on STM32F412

Status: accepted (pending user review)

## Context
- Hopter's own QEMU runner uses `-machine netduinoplus2` (.cargo/config.toml:2) and the `qemu = ["stm32f405"]` feature (Cargo.toml:54-55); memory.x declares RAM 128K @ 0x20000000, CCMRAM 64K, FLASH 1024K (memory.x:6-8). See pilot/Q1_Q2_Q3.md, FACT-000.
- Host QEMU is 6.2.0 and lists `netduinoplus2` (Cortex-M4) (FACT-QEMUV). No STM32F412 machine exists in it.
- Gate V6 validates on physical STM32F412 hardware (feature `stm32f412`, Cargo.toml:47).

## Decision
Campaign emulation runs the `qemu` (F405 vector table) build on `netduinoplus2`; hardware validation (V6) runs the `stm32f412` build. Firmware used on QEMU and on hardware differ in feature flag and memory map, so QEMU results are logical/ordering evidence only (icount; no timing claims) and V6 must establish that the oracle's verdicts agree on F412.

## Consequences
- Peripheral/vector-table differences between F405 and F412 are not exercised in QEMU.
- RAM addresses and field offsets must be measured per build (FACT-P05: Rust layout unknown).
- The one-restart bound (FACT-RST1, src/task/trampoline.rs:68-70) is recorded and applies to both targets.
- Open: `qemu-plugin.h` is missing on this host (FACT-QEMU unverified); the memtrace plugin cannot be built until the header matching QEMU 6.2 is supplied. Any `-icount` change still needs its own ADR.
