/* callers.c —— 记录每次进入 WATCH 时的 x30 和最近 6 个 TB，最多 N 次 */
#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

#define WATCH  0x10F937F90ULL
#define NHIST  8
#define MAXCPU 8
#define MAXLOG 20

static uint64_t hist[MAXCPU][NHIST];
static int hpos[MAXCPU];
static int nlog;

static void rec_cb(unsigned int cpu_index, void *udata)
{
    uint64_t pc = (uint64_t)(uintptr_t)udata;
    if (cpu_index >= MAXCPU) return;
    hist[cpu_index][hpos[cpu_index]] = pc;
    hpos[cpu_index] = (hpos[cpu_index] + 1) % NHIST;
}

static void watch_cb(unsigned int cpu_index, void *udata)
{
    (void)udata;
    if (nlog >= MAXLOG) return;
    GArray *regs = qemu_plugin_get_registers();
    if (!regs) return;
    uint64_t x30 = 0, x0 = 0, sp = 0;
    for (guint i = 0; i < regs->len; i++) {
        qemu_plugin_reg_descriptor *d =
            &g_array_index(regs, qemu_plugin_reg_descriptor, i);
        if (!d->name) continue;
        GByteArray *b = g_byte_array_new();
        if (qemu_plugin_read_register(d->handle, b) == 8) {
            uint64_t v; memcpy(&v, b->data, 8);
            if (!strcmp(d->name,"x30")) x30 = v;
            else if (!strcmp(d->name,"x0")) x0 = v;
            else if (!strcmp(d->name,"sp")) sp = v;
        }
        g_byte_array_free(b, TRUE);
    }
    g_array_free(regs, TRUE);
    fprintf(stderr, "CALL[%d] cpu=%u x0=0x%" PRIx64 " x1=0x%" PRIx64
                    " sp=0x%" PRIx64 "\n", nlog, cpu_index, x30, x0, sp);
    int p = hpos[cpu_index];
    for (int k = 6; k >= 1; k--) {
        int idx = ((p - k) % NHIST + NHIST) % NHIST;
        if (hist[cpu_index][idx])
            fprintf(stderr, "        [-%d] 0x%" PRIx64 "\n", k, hist[cpu_index][idx]);
    }
    nlog++;
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t pc = qemu_plugin_tb_vaddr(tb);
    if (pc == WATCH)
        qemu_plugin_register_vcpu_tb_exec_cb(tb, watch_cb,
                                             QEMU_PLUGIN_CB_R_REGS, NULL);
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
