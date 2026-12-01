# P3 — memtrace plugin evidence

## FACT-QEMU: header and ABI
- Header: QEMU `v6.2.0` `include/qemu/qemu-plugin.h`, fetched from https://gitlab.com/qemu-project/qemu/-/raw/v6.2.0/include/qemu/qemu-plugin.h and independently from https://raw.githubusercontent.com/qemu/qemu/v6.2.0/include/qemu/qemu-plugin.h: both sha256 `82c233fc6ab1a9649a26b1a4eae69e94ba2452d280bd82076372ea6bd1a0753f` (593 lines). Pinned at plugins/memtrace/qemu-plugin.h; `plugins/memtrace/Makefile` runs `sha256sum -c qemu-plugin.h.sha256` before compiling.
- `QEMU_PLUGIN_VERSION 1` (header:53). Build: `make -C plugins/memtrace` => `cc -std=c11 -Wall -Wextra -Wno-unused-parameter -Werror -fPIC -shared ... $(pkg-config --cflags glib-2.0)` with no warnings.
- Load: `qemu-system-arm -machine netduinoplus2 ... -plugin plugins/memtrace/memtrace.so,out=<f>` on B0 and B1r: exit 0, trace written; no ABI error.
- `-plugin` syntax in 6.2 (`qemu-system-arm -h`): `-plugin [file=]<file>[,<argname>=<argvalue>]`; plugin argv entries are the `argname=argvalue` strings.
- No plugin API to read guest memory or an access's stored value exists in this header (`grep -i "read_mem\|qemu_plugin_read"` => no match). Mem callbacks give `meminfo` + `vaddr` only, so the trace logs addresses and sizes, not values. CUR_TASK_CTXT_PTR transitions are logged as store events to its address.

## Determinism needs -icount (ADR-003)
- No `-icount`, B0, two runs: trace sizes 3257054 vs 3250502 bytes; `cmp` differs at byte 115649.
- `-icount shift=0,align=off,sleep=off`: B0 x3 sha256 prefix b32c591c9b4b953c (3080222 bytes), B1r x3 d92eb7a4fdd90a8f (3086234 bytes); each triple identical.
- Baseline B0 and B1r both end at instruction 105019041 (run length fixed by the guest's tick-based end condition, not by code size).

## FACT-MEM: memory map
- firmware/memory/memory.x:6-7: `RAM ORIGIN = 0x20000000, LENGTH = 128K`; `CCMRAM ORIGIN = 0x10000000, LENGTH = 64K` => SRAM [0x20000000,0x20020000), CCMRAM [0x10000000,0x10010000). QEMU netduinoplus2 backing of those ranges is not independently checked; the test asserts every logged access falls inside them.
