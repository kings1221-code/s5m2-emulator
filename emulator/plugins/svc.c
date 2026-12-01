/* Log T-Kernel syscall targets in execution order (capped). */
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
static GMutex lock;
static unsigned long long seq;
static unsigned long long last_fn, last_a, last_b;

static void on_insn(unsigned cpu, void *opaque)
{
    GArray *regs;
    GByteArray *data = g_byte_array_new();
    uint64_t v[8] = {0};
    static const char *want[] = { "x0", "x1", "x2", "x3", "x8", "x9", "x16", "x30" };

    if (cpu == 0) {
        return;
    }
    regs = qemu_plugin_get_registers();
    for (guint i = 0; i < regs->len; i++) {
        qemu_plugin_reg_descriptor *r = &g_array_index(regs, qemu_plugin_reg_descriptor, i);

        for (int k = 0; k < 8; k++) {
            if (!strcmp(r->name, want[k])) {
                g_byte_array_set_size(data, 0);
                if (qemu_plugin_read_register(r->handle, data) == 8) {
                    memcpy(&v[k], data->data, 8);
                }
            }
        }
    }
    g_byte_array_unref(data);
    g_array_unref(regs);

    g_mutex_lock(&lock);
    if (v[6] != last_fn || v[0] != last_a || v[1] != last_b) {
        last_fn = v[6]; last_a = v[0]; last_b = v[1];
        seq++;
        fprintf(stderr, "SVC n=%llu fn=0x%" PRIx64 " x0=0x%" PRIx64
                " x1=0x%" PRIx64 " x2=0x%" PRIx64 " x3=0x%" PRIx64
                " x8=0x%" PRIx64 "\n",
                seq, v[6], v[0], v[1], v[2], v[3], v[4]);
    }
    g_mutex_unlock(&lock);
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t va = qemu_plugin_tb_vaddr(tb);
    size_t n = qemu_plugin_tb_n_insns(tb);

    for (size_t i = 0; i < n; i++) {
        struct qemu_plugin_insn *insn = qemu_plugin_tb_get_insn(tb, i);

        if (qemu_plugin_insn_vaddr(insn) == 0x10f95a784ULL) {
            qemu_plugin_register_vcpu_insn_exec_cb(insn, on_insn,
                                                   QEMU_PLUGIN_CB_R_REGS,
                                                   (void *)(uintptr_t)va);
        }
    }
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    g_mutex_init(&lock);
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
    return 0;
}
