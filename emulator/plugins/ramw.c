/* Aggregate RTOS RAM stores by 1 MiB physical page. */
#include <inttypes.h>
#include <stdio.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
static GHashTable *pages;          /* page -> GUINT_TO_POINTER(count) */
static GMutex lock;
static unsigned long long total, printed;

static void maybe_print(void)
{
    GHashTableIter it;
    gpointer k, v;
    unsigned n = 0;

    if (total - printed < 4000000) {
        return;
    }
    printed = total;
    fprintf(stderr, "RAMW total=%llu\n", total);
    g_hash_table_iter_init(&it, pages);
    while (g_hash_table_iter_next(&it, &k, &v)) {
        fprintf(stderr, "RAMW page=0x%" PRIx64 " count=%u\n",
                (uint64_t)(uintptr_t)k, GPOINTER_TO_UINT(v));
        if (++n > 24) break;
    }
}

static void on_mem(unsigned cpu, qemu_plugin_meminfo_t info, uint64_t va,
                   void *opaque)
{
    struct qemu_plugin_hwaddr *hw;
    uint64_t pa, page;
    unsigned cnt;

    if (cpu == 0 || !qemu_plugin_mem_is_store(info)) {
        return;
    }
    hw = qemu_plugin_get_hwaddr(info, va);
    if (!hw || qemu_plugin_hwaddr_is_io(hw)) {
        return;
    }
    pa = qemu_plugin_hwaddr_phys_addr(hw);
    if (pa < 0x100000000ULL || pa >= 0x600000000ULL) {
        return;
    }
    page = pa >> 20;
    g_mutex_lock(&lock);
    total++;
    cnt = GPOINTER_TO_UINT(g_hash_table_lookup(pages, (gpointer)(uintptr_t)page));
    g_hash_table_insert(pages, (gpointer)(uintptr_t)page,
                        GUINT_TO_POINTER(cnt + 1));
    maybe_print();
    g_mutex_unlock(&lock);
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    size_t n = qemu_plugin_tb_n_insns(tb);

    for (size_t i = 0; i < n; i++) {
        struct qemu_plugin_insn *insn = qemu_plugin_tb_get_insn(tb, i);

        qemu_plugin_register_vcpu_mem_cb(insn, on_mem, QEMU_PLUGIN_CB_NO_REGS,
                                         QEMU_PLUGIN_MEM_W, NULL);
    }
}

static void on_exit(qemu_plugin_id_t id, void *p)
{
    GHashTableIter it;
    gpointer k, v;

    fprintf(stderr, "RAMW FINAL total=%llu\n", total);
    g_hash_table_iter_init(&it, pages);
    while (g_hash_table_iter_next(&it, &k, &v)) {
        fprintf(stderr, "RAMW F page=0x%" PRIx64 " count=%u\n",
                (uint64_t)(uintptr_t)k, GPOINTER_TO_UINT(v));
    }
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    pages = g_hash_table_new(g_direct_hash, g_direct_equal);
    g_mutex_init(&lock);
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
    qemu_plugin_register_atexit_cb(id, on_exit, NULL);
    return 0;
}
