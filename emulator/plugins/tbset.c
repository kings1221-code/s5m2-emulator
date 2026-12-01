/* Log every unique translated block executed by the RTOS cores. */
#include <inttypes.h>
#include <stdio.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
static GHashTable *seen;
static GMutex lock;
static unsigned long long total;

static void on_tb(unsigned cpu, void *opaque)
{
    uint64_t pc = (uintptr_t)opaque;

    if (cpu == 0) {
        return;
    }
    g_mutex_lock(&lock);
    total++;
    if (g_hash_table_add(seen, (gpointer)(uintptr_t)pc)) {
        fprintf(stderr, "TB cpu=%u pc=0x%" PRIx64 "\n", cpu, pc);
    }
    g_mutex_unlock(&lock);
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t va = qemu_plugin_tb_vaddr(tb);

    if (va < 0x10f926000ULL || va >= 0x11eec0000ULL) {
        return;
    }
    qemu_plugin_register_vcpu_tb_exec_cb(tb, on_tb, QEMU_PLUGIN_CB_NO_REGS,
                                         (void *)(uintptr_t)va);
}

static void on_exit(qemu_plugin_id_t id, void *p)
{
    fprintf(stderr, "TB total_exec=%llu unique=%u\n", total,
            g_hash_table_size(seen));
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    seen = g_hash_table_new(g_direct_hash, g_direct_equal);
    g_mutex_init(&lock);
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
    qemu_plugin_register_atexit_cb(id, on_exit, NULL);
    return 0;
}
