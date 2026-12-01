#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

static int nreport;
static uint64_t watch_pc;

static void insn_cb(unsigned int cpu_index, void *udata)
{
    uint64_t pc = (uint64_t)(uintptr_t)udata;
    (void)cpu_index;
    if (nreport >= 6 || pc != watch_pc) return;

    GArray *regs = qemu_plugin_get_registers();
    if (!regs) return;
    for (guint i = 0; i < regs->len; i++) {
        qemu_plugin_reg_descriptor *d =
            &g_array_index(regs, qemu_plugin_reg_descriptor, i);
        if (d->name && strcmp(d->name, "x19") == 0) {
            GByteArray *buf = g_byte_array_new();
            int sz = qemu_plugin_read_register(d->handle, buf);
            if (sz == 8) {
                uint64_t v;
                memcpy(&v, buf->data, 8);
                fprintf(stderr, "REG: pc=0x%" PRIx64 " x19=0x%" PRIx64 "\n", pc, v);
                nreport++;
                /* 试着读 x19 处的 32 字节 */
                GByteArray *mem = g_byte_array_new();
                if (qemu_plugin_read_memory_vaddr(v, mem, 32)) {
                    char hex[80] = {0};
                    for (guint k = 0; k < mem->len && k < 32; k++)
                        sprintf(hex + k*2, "%02x", mem->data[k]);
                    fprintf(stderr, "     [0x%" PRIx64 "] = %s\n", v, hex);
                }
                g_byte_array_free(mem, TRUE);
            }
            g_byte_array_free(buf, TRUE);
        }
    }
    g_array_free(regs, TRUE);
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    (void)id;
    size_t n = qemu_plugin_tb_n_insns(tb);
    for (size_t i = 0; i < n; i++) {
        struct qemu_plugin_insn *insn = qemu_plugin_tb_get_insn(tb, i);
        uint64_t pc = qemu_plugin_insn_vaddr(insn);
        if (pc == 0x40F988F54ULL || pc == 0x40F988F50ULL) {
            watch_pc = pc;
            qemu_plugin_register_vcpu_insn_exec_cb(insn, insn_cb,
                                                   QEMU_PLUGIN_CB_R_REGS,
                                                   (void *)(uintptr_t)pc);
        }
    }
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    (void)info; (void)argc; (void)argv;
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
    return 0;
}
