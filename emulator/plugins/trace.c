/* trace.c —— 记录 CPU1 前 N 个 TB 的地址序列 */
#include <stdio.h>
#include <inttypes.h>
#include <qemu-plugin.h>
QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
#define N 60
static int n;
static void cb(unsigned int cpu, void *udata)
{
    if (cpu != 1 || n >= N) return;
    fprintf(stderr, "TR %3d 0x%" PRIx64 "\n", n, (uint64_t)(uintptr_t)udata);
    n++;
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
