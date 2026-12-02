    .syntax unified
    .cpu cortex-m4
    .thumb
    .section .vectors, "a"
    .word 0x20020000
    .word reset + 1
    .text
    .thumb_func
reset:
    ldr r0, =0x22000000     @ bit-band alias of SRAM bit 0 (word 0x20000000)
    ldr r2, =0x20000000
    movs r1, #1
    str r1, [r0]            @ alias store sets bit 0 of 0x20000000
    ldr r3, [r2]            @ plain load: reads 1 if the alias is live
    str r3, [r2, #4]        @ keep the value visible in SRAM
    movs r0, #0x18
    ldr r1, =0x20026
    bkpt 0xab               @ semihosting SYS_EXIT
    b .
    .ltorg
