#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

static int done;
#define NHIST 24
#define MAXCPU 8
static uint64_t hist[MAXCPU][NHIST];
static int hpos[MAXCPU];

static void rec_cb(unsigned int cpu_index, void *udata)
{
    uint64_t pc = (uint64_t)(uintptr_t)udata;
    if (cpu_index >= MAXCPU) return;
    hist[cpu_index][hpos[cpu_index]] = pc;
    hpos[cpu_index] = (hpos[cpu_index] + 1) % NHIST;
}

static void tb0_cb(unsigned int cpu_index, void *udata)
{
    (void)udata;
    if (done >= 4) return;
    fprintf(stderr, "W30: cpu=%u 进入 0x10F958CA0，最近 12 个 TB：\n", cpu_index);
    {
        int p = hpos[cpu_index];
        for (int k = 12; k > 0; k--) {
            int idx = (p - k + NHIST*4) % NHIST;
            if (hist[cpu_index][idx])
                fprintf(stderr, "   [-%2d] 0x%" PRIx64 "\n", k, hist[cpu_index][idx]);
        }
    }
    GArray *regs = qemu_plugin_get_registers();
    if (!regs) { fprintf(stderr, "TB0: 拿不到寄存器表\n"); done++; return; }
    static const char *want[] = {"x30", "x29", "sp", "x0", "x1", "pc"};
    for (guint i = 0; i < regs->len; i++) {
        qemu_plugin_reg_descriptor *d =
            &g_array_index(regs, qemu_plugin_reg_descriptor, i);
        if (!d->name) continue;
        for (int k = 0; k < 6; k++) {
            if (strcmp(d->name, want[k]) == 0) {
                GByteArray *buf = g_byte_array_new();
                int sz = qemu_plugin_read_register(d->handle, buf);
                if (sz > 0 && sz <= 8) {
                    uint64_t v = 0;
                    memcpy(&v, buf->data, sz);
                    fprintf(stderr, "TB0: %-4s = 0x%" PRIx64 "\n", d->name, v);
                } else {
                    fprintf(stderr, "TB0: %-4s 读取失败 sz=%d\n", d->name, sz);
                }
                g_byte_array_free(buf, TRUE);
            }
        }
    }
    g_array_free(regs, TRUE);
    done++;
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t pc = qemu_plugin_tb_vaddr(tb);
    if (pc == 0x10F958CA0ULL) {
        qemu_plugin_register_vcpu_tb_exec_cb(tb, tb0_cb,
                                             QEMU_PLUGIN_CB_R_REGS, NULL);
    }
    qemu_plugin_register_vcpu_tb_exec_cb(tb, rec_cb,
                                         QEMU_PLUGIN_CB_NO_REGS,
                                         (void *)(uintptr_t)pc);
    (void)id;
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    (void)info; (void)argc; (void)argv;
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
    return 0;
}
