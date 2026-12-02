# P08a: SRAM bit-band alias on netduinoplus2 (QEMU 6.2.0)

Source: validation/fixtures/bitband.S (arm-none-eabi-as/ld, bitband.ld), driven through
host/ppe/qemu/launch.py (the probe script itself was a scratch file and is not kept; the gdb
read of 0x20000000 below is reproducible with host/ppe/inject/rsp.py at the exit bkpt) (ICOUNT flags per ADR-003),
memtrace v1 (before EV_ALIAS).

Program: store 1 to 0x22000000 (alias of bit 0 of word 0x20000000), plain load of 0x20000000,
store that value to 0x20000004, semihosting exit.

Observed at the exit bkpt (gdb `m`):

    word 0x20000000 = 01000000
    word 0x20000004 = 01000000

=> the alias store set bit 0 of 0x20000000: the SRAM bit-band alias is live on this machine.

memtrace v1 trace of the same run (2 records only):

    insn=5 pc=0x08000014 addr=0x20000000 LOAD  size=4
    insn=6 pc=0x08000016 addr=0x20000004 STORE size=4

=> the store to 0x22000000 (insn 4) is NOT logged: v1 drops every access outside SRAM/CCMRAM
(plugins/memtrace/memtrace.c mem_cb). An oracle rule keyed on logged alias accesses needs the
plugin to emit them (EV_ALIAS, P8a).

After the P8a plugin change (EV_ALIAS = 7), same program, same command:

    insn=4 pc=0x08000012 addr=0x22000000 ALIAS size=4
    insn=5 pc=0x08000014 addr=0x20000000 LOAD  size=4
    insn=6 pc=0x08000016 addr=0x20000004 STORE size=4

Records 5 and 6 are byte-identical to the v1 trace (insn, pc, addr, kind, size).
