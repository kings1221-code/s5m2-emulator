/* cond.c —— 条件断点：在 WATCH 处读 x30，为 0 时打印历史与寄存器 */
#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

#define WATCH   0x10F958C50ULL
#define NHIST   32
#define MAXCPU  8

static uint64_t hist[MAXCPU][NHIST];
static int hpos[MAXCPU];
static int done;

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
    if (done >= 3) return;
    GArray *regs = qemu_plugin_get_registers();
    if (!regs) return;
    uint64_t x30 = 0, x0 = 0, x29 = 0, sp = 0;
    int got = 0;
    for (guint i = 0; i < regs->len; i++) {
        qemu_plugin_reg_descriptor *d =
            &g_array_index(regs, qemu_plugin_reg_descriptor, i);
        if (!d->name) continue;
        GByteArray *buf = g_byte_array_new();
        if (qemu_plugin_read_register(d->handle, buf) == 8) {
            uint64_t v; memcpy(&v, buf->data, 8);
            if (!strcmp(d->name, "x30")) { x30 = v; got |= 1; }
            else if (!strcmp(d->name, "x0")) x0 = v;
            else if (!strcmp(d->name, "x29")) x29 = v;
            else if (!strcmp(d->name, "sp")) sp = v;
        }
        g_byte_array_free(buf, TRUE);
    }
    g_array_free(regs, TRUE);
    if (!(got & 1)) return;
    if (x30 != 0) return;              /* 只看 LR=0 的那次 */
    fprintf(stderr, "COND: cpu=%u 进入 0x%llX 且 x30==0\n",
            cpu_index, (unsigned long long)WATCH);
    fprintf(stderr, "      x0=0x%" PRIx64 " x29=0x%" PRIx64 " sp=0x%" PRIx64 "\n",
            x0, x29, sp);
    int p = hpos[cpu_index];
    for (int k = NHIST; k > 0; k--) {
        int idx = ((p - k) % NHIST + NHIST) % NHIST;
        if (hist[cpu_index][idx])
            fprintf(stderr, "   [-%2d] 0x%" PRIx64 "\n", k, hist[cpu_index][idx]);
    }
    done++;
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t pc = qemu_plugin_tb_vaddr(tb);
    if (pc == WATCH) {
        qemu_plugin_register_vcpu_tb_exec_cb(tb, watch_cb,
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
