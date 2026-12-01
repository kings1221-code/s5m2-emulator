/* hist.c —— TB 级执行历史环形缓冲
 * 当执行到 WATCH_PC 时把最近 NHIST 个 TB 的地址打到 stderr。 */
#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

#define NHIST 48
#define MAXCPU 8
#define WATCH_PC 0x0ULL

static uint64_t hist[MAXCPU][NHIST];
static int hpos[MAXCPU];
static int ndump;

static void tb_exec_cb(unsigned int cpu_index, void *udata)
{
    uint64_t pc = (uint64_t)(uintptr_t)udata;
    if (cpu_index >= MAXCPU) return;
    if (pc == WATCH_PC) {
        if (ndump < 3) {
            int p = hpos[cpu_index];
            fprintf(stderr, "HIST: cpu=%u 到达地址0，最近 %d 个 TB：\n",
                    cpu_index, NHIST);
            for (int k = 0; k < NHIST; k++) {
                int idx = (p + k) % NHIST;
                uint64_t v = hist[cpu_index][idx];
                if (v) fprintf(stderr, "   [%2d] 0x%" PRIx64 "\n", k, v);
            }
            ndump++;
        }
    }
    hist[cpu_index][hpos[cpu_index]] = pc;
    hpos[cpu_index] = (hpos[cpu_index] + 1) % NHIST;
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t pc = qemu_plugin_tb_vaddr(tb);
    qemu_plugin_register_vcpu_tb_exec_cb(tb, tb_exec_cb,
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
