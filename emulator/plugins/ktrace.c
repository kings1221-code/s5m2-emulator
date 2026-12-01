/* ktrace.c —— 从内核入口开始记录 CPU1 的 TB 序列 */
#include <stdio.h>
#include <inttypes.h>
#include <qemu-plugin.h>
QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
#define N 600
static int started, n;
static void cb(unsigned int cpu, void *udata)
{
    uint64_t pc = (uint64_t)(uintptr_t)udata;
    if (cpu != 1) return;
    if (!started) {
        if (pc != 0x10F938020ULL) return;
        started = 1;
        fprintf(stderr, "KT: 到达内核入口\n");
    }
    if (n < N) { fprintf(stderr, "KT %3d 0x%" PRIx64 "\n", n, pc); n++; }
}
static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    qemu_plugin_register_vcpu_tb_exec_cb(tb, cb, QEMU_PLUGIN_CB_NO_REGS,
                                         (void *)(uintptr_t)qemu_plugin_tb_vaddr(tb));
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
