/* Count RTOS MMIO accesses per physical address; dump the hottest ones
 * periodically (triggered by reads of the RTOS tick registers). */
#include <inttypes.h>
#include <stdio.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
static GHashTable *counts;
static GMutex lock;
static unsigned long long total;
static unsigned dumps;

typedef struct {
    uint64_t addr;
    uint64_t count;
} Entry;

static void dump(void)
{
    GArray *e = g_array_new(FALSE, FALSE, sizeof(Entry));
    GHashTableIter it;
    gpointer k, v;

    g_hash_table_iter_init(&it, counts);
    while (g_hash_table_iter_next(&it, &k, &v)) {
        Entry x = { (uint64_t)(uintptr_t)k, GPOINTER_TO_UINT(v) };

        g_array_append_val(e, x);
    }
    for (guint i = 0; i < e->len; i++) {
        for (guint j = i + 1; j < e->len; j++) {
            Entry *a = &g_array_index(e, Entry, i);
            Entry *b = &g_array_index(e, Entry, j);

            if (b->count > a->count) {
                Entry t = *a; *a = *b; *b = t;
            }
        }
    }
    fprintf(stderr, "MMIO dump=%u total=%llu\n", ++dumps, total);
    for (guint i = 0; i < e->len && i < 24; i++) {
        Entry *a = &g_array_index(e, Entry, i);

        fprintf(stderr, "MMIO addr=0x%" PRIx64 " count=%" PRIu64 "\n",
                a->addr, a->count);
    }
    g_array_free(e, TRUE);
}

static void on_mem(unsigned cpu, qemu_plugin_meminfo_t info, uint64_t va,
                   void *opaque)
{
    struct qemu_plugin_hwaddr *hw;
    uint64_t pa;
    unsigned cnt;

    if (cpu == 0) {
        return;
    }
    hw = qemu_plugin_get_hwaddr(info, va);
    if (!hw || !qemu_plugin_hwaddr_is_io(hw)) {
        return;
    }
    pa = qemu_plugin_hwaddr_phys_addr(hw);
    g_mutex_lock(&lock);
    total++;
    cnt = GPOINTER_TO_UINT(g_hash_table_lookup(counts, (gpointer)(uintptr_t)pa));
    g_hash_table_insert(counts, (gpointer)(uintptr_t)pa,
                        GUINT_TO_POINTER(cnt + 1));
    if ((pa == 0x0e0000c0 || pa == 0x0e0000c4) && (total % 4000) == 0) {
        dump();
    }
    g_mutex_unlock(&lock);
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    size_t n = qemu_plugin_tb_n_insns(tb);

    for (size_t i = 0; i < n; i++) {
        struct qemu_plugin_insn *insn = qemu_plugin_tb_get_insn(tb, i);

        qemu_plugin_register_vcpu_mem_cb(insn, on_mem, QEMU_PLUGIN_CB_NO_REGS,
                                         QEMU_PLUGIN_MEM_RW, NULL);
    }
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    counts = g_hash_table_new(g_direct_hash, g_direct_equal);
    g_mutex_init(&lock);
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
    return 0;
}
