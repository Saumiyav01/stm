/*
 * memtrace: QEMU 6.2 TCG plugin (API v1) writing a deterministic binary trace.
 *
 * Plugin args (QEMU `-plugin memtrace.so,<k>=<v>,...`):
 *   out=<path>     trace file (required)
 *   entry=<hex>    address of start_unwind_entry (FACT-P01B), optional
 *   ctx=<hex>      address of CUR_TASK_CTXT_PTR (FACT-P05), optional
 *   sites=<path>   text file, one hex panic-site address per line, optional
 *   events=compact do not write LOAD/STORE records (kinds 1, 2); every other kind is kept,
 *                  so a hung run's trace stays small (campaign point runs)
 *   events=full    the default: everything
 *
 * ALIAS events (kind 7) log any access in 0x22000000-0x23FFFFFF (FACT-BITBAND).
 *
 * Trace: 8-byte magic, then 18-byte little-endian records:
 *   u64 insn   instructions executed so far on the vcpu, including this one
 *   u32 pc     address of the instruction that caused the event
 *   u32 addr   data address (loads/stores) or SVC number (EV_SVC), else 0
 *   u8  kind   enum ev_kind
 *   u8  size   access size in bytes (loads/stores), else 0
 * The 6.2 plugin API cannot read guest memory, so stored values are not logged.
 */
#include <glib.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "qemu-plugin.h"

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

#define SRAM_BASE 0x20000000u /* FACT-MEM */
#define SRAM_END  0x20020000u
#define CCM_BASE  0x10000000u /* FACT-MEM */
#define CCM_END   0x10010000u
#define ALIAS_BASE 0x22000000u /* FACT-BITBAND: SRAM bit-band alias */
#define ALIAS_END  0x24000000u

#define SVC_PREPARE 252u /* FACT-P01B: TaskUnwindPrepare */
#define SVC_LAND    253u /* FACT-P01B: TaskUnwindLand */
#define SVC_STACK   255u /* FACT-P01: prologue overflow path */

enum ev_kind {
    EV_LOAD = 1,
    EV_STORE = 2,
    EV_CTX_STORE = 3, /* store to CUR_TASK_CTXT_PTR */
    EV_SITE = 4,
    EV_UNWIND_ENTRY = 5,
    EV_SVC = 6,
    EV_ALIAS = 7, /* load/store in the bit-band alias range; addr = alias address */
};

_Static_assert(sizeof(void *) == 8, "svc udata packing needs a 64-bit host");

static const char MAGIC[8] = "PPEMTR01";

static FILE *out;
static uint64_t insn_count;
static uint32_t entry_pc;
static uint32_t ctx_addr;
static bool have_entry;
static bool have_ctx;
static GHashTable *sites;
static bool compact;

static void put_le(uint8_t *p, uint64_t v, int n)
{
    for (int i = 0; i < n; i++) {
        p[i] = (uint8_t)(v >> (8 * i));
    }
}

static void emit(enum ev_kind kind, uint32_t pc, uint32_t addr, uint8_t size)
{
    uint8_t rec[18];

    put_le(rec, insn_count, 8);
    put_le(rec + 8, pc, 4);
    put_le(rec + 12, addr, 4);
    rec[16] = (uint8_t)kind;
    rec[17] = size;
    if (fwrite(rec, sizeof rec, 1, out) != 1) {
        fprintf(stderr, "memtrace: write failed\n");
        abort();
    }
}

static bool in_range(uint64_t a, uint32_t lo, uint32_t hi)
{
    return a >= lo && a < hi;
}

static void mem_cb(unsigned int vcpu, qemu_plugin_meminfo_t info,
                   uint64_t vaddr, void *udata)
{
    uint32_t pc = (uint32_t)(uintptr_t)udata;
    uint8_t size = (uint8_t)(1u << qemu_plugin_mem_size_shift(info));
    bool store = qemu_plugin_mem_is_store(info);

    if (in_range(vaddr, ALIAS_BASE, ALIAS_END)) {
        emit(EV_ALIAS, pc, (uint32_t)vaddr, size);
        return;
    }
    if (!in_range(vaddr, SRAM_BASE, SRAM_END) &&
        !in_range(vaddr, CCM_BASE, CCM_END)) {
        return;
    }
    if (store && have_ctx && vaddr == ctx_addr) {
        emit(EV_CTX_STORE, pc, (uint32_t)vaddr, size);
    } else {
        if (!compact) {
            emit(store ? EV_STORE : EV_LOAD, pc, (uint32_t)vaddr, size);
        }
    }
}

static void site_cb(unsigned int vcpu, void *udata)
{
    emit(EV_SITE, (uint32_t)(uintptr_t)udata, 0, 0);
}

static void entry_cb(unsigned int vcpu, void *udata)
{
    emit(EV_UNWIND_ENTRY, (uint32_t)(uintptr_t)udata, 0, 0);
}

/* udata packs pc (low 32 bits) and the SVC number (high 32 bits). */
static void svc_cb(unsigned int vcpu, void *udata)
{
    uint64_t v = (uint64_t)(uintptr_t)udata;

    emit(EV_SVC, (uint32_t)v, (uint32_t)(v >> 32), 0);
}

/* Thumb `svc #imm8` is the 16-bit encoding 0xDFii (FACT-P01: `dfff svc 255`). */
static bool thumb_svc(struct qemu_plugin_insn *insn, uint32_t *imm)
{
    const uint8_t *b;

    if (qemu_plugin_insn_size(insn) != 2) {
        return false;
    }
    b = qemu_plugin_insn_data(insn);
    if (b[1] != 0xDF) {
        return false;
    }
    *imm = b[0];
    return true;
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    size_t n = qemu_plugin_tb_n_insns(tb);

    for (size_t i = 0; i < n; i++) {
        struct qemu_plugin_insn *insn = qemu_plugin_tb_get_insn(tb, i);
        uint32_t pc = (uint32_t)qemu_plugin_insn_vaddr(insn);
        uint32_t imm;

        /* Counter first: callbacks on one insn run in registration order. */
        qemu_plugin_register_vcpu_insn_exec_inline(
            insn, QEMU_PLUGIN_INLINE_ADD_U64, &insn_count, 1);

        if (sites && g_hash_table_contains(sites, GUINT_TO_POINTER(pc))) {
            qemu_plugin_register_vcpu_insn_exec_cb(
                insn, site_cb, QEMU_PLUGIN_CB_NO_REGS, GUINT_TO_POINTER(pc));
        }
        if (have_entry && pc == entry_pc) {
            qemu_plugin_register_vcpu_insn_exec_cb(
                insn, entry_cb, QEMU_PLUGIN_CB_NO_REGS, GUINT_TO_POINTER(pc));
        }
        if (thumb_svc(insn, &imm) &&
            (imm == SVC_PREPARE || imm == SVC_LAND || imm == SVC_STACK)) {
            uint64_t v = (uint64_t)pc | ((uint64_t)imm << 32);

            qemu_plugin_register_vcpu_insn_exec_cb(
                insn, svc_cb, QEMU_PLUGIN_CB_NO_REGS, (void *)(uintptr_t)v);
        }
        qemu_plugin_register_vcpu_mem_cb(
            insn, mem_cb, QEMU_PLUGIN_CB_NO_REGS, QEMU_PLUGIN_MEM_RW,
            GUINT_TO_POINTER(pc));
    }
}

static void at_exit(qemu_plugin_id_t id, void *udata)
{
    if (fclose(out) != 0) {
        fprintf(stderr, "memtrace: close failed\n");
        abort();
    }
}

static bool parse_hex(const char *s, uint32_t *v)
{
    char *end;
    unsigned long x;

    x = strtoul(s, &end, 16);
    if (end == s || *end != '\0' || x > UINT32_MAX) {
        return false;
    }
    *v = (uint32_t)x;
    return true;
}

static bool load_sites(const char *path)
{
    gchar *text;
    gchar **lines;
    bool ok = true;

    if (!g_file_get_contents(path, &text, NULL, NULL)) {
        fprintf(stderr, "memtrace: cannot read sites=%s\n", path);
        return false;
    }
    sites = g_hash_table_new(g_direct_hash, g_direct_equal);
    lines = g_strsplit(text, "\n", -1);
    for (gchar **l = lines; *l; l++) {
        uint32_t pc;

        g_strstrip(*l);
        if (**l == '\0') {
            continue;
        }
        if (!parse_hex(*l, &pc)) {
            fprintf(stderr, "memtrace: bad site address '%s'\n", *l);
            ok = false;
            break;
        }
        g_hash_table_add(sites, GUINT_TO_POINTER(pc));
    }
    g_strfreev(lines);
    g_free(text);
    return ok;
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    const char *out_path = NULL;

    if (!info->system_emulation || info->system.max_vcpus != 1) {
        fprintf(stderr, "memtrace: needs system emulation with one vcpu\n");
        return 1;
    }
    for (int i = 0; i < argc; i++) {
        gchar **kv = g_strsplit(argv[i], "=", 2);
        bool ok = kv[0] && kv[1];

        if (ok && !strcmp(kv[0], "out")) {
            out_path = g_strdup(kv[1]);
        } else if (ok && !strcmp(kv[0], "entry")) {
            ok = have_entry = parse_hex(kv[1], &entry_pc);
        } else if (ok && !strcmp(kv[0], "ctx")) {
            ok = have_ctx = parse_hex(kv[1], &ctx_addr);
        } else if (ok && !strcmp(kv[0], "sites")) {
            ok = load_sites(kv[1]);
        } else if (ok && !strcmp(kv[0], "events")) {
            compact = !strcmp(kv[1], "compact");
            ok = compact || !strcmp(kv[1], "full");
        } else {
            ok = false;
        }
        g_strfreev(kv);
        if (!ok) {
            fprintf(stderr, "memtrace: bad argument '%s'\n", argv[i]);
            return 1;
        }
    }
    if (!out_path) {
        fprintf(stderr, "memtrace: out=<path> is required\n");
        return 1;
    }
    out = fopen(out_path, "wb");
    if (!out || fwrite(MAGIC, sizeof MAGIC, 1, out) != 1) {
        fprintf(stderr, "memtrace: cannot write %s\n", out_path);
        return 1;
    }
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
    qemu_plugin_register_atexit_cb(id, at_exit, NULL);
    return 0;
}
