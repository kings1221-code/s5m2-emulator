/* hot.c —— 统计 RTOS（CPU1）执行过的 TB 地址直方图 */
#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

#define NBUCKET 4096
static uint64_t key[NBUCKET];
static uint64_t cnt[NBUCKET];

static void rec_cb(unsigned int cpu_index, void *udata)
{
    uint64_t pc = (uint64_t)(uintptr_t)udata;
    if (cpu_index != 1) return;
    uint64_t h = (pc * 2654435761u) % NBUCKET;
    for (int probe = 0; probe < 32; probe++) {
        uint64_t i = (h + probe) % NBUCKET;
        if (key[i] == pc) { cnt[i]++; return; }
        if (key[i] == 0) { key[i] = pc; cnt[i] = 1; return; }
    }
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t pc = qemu_plugin_tb_vaddr(tb);
    qemu_plugin_register_vcpu_tb_exec_cb(tb, rec_cb, QEMU_PLUGIN_CB_NO_REGS,
                                         (void *)(uintptr_t)pc);
    (void)id;
}

static void fini(qemu_plugin_id_t id, void *userdata)
{
    (void)id; (void)userdata;
    /* 取前 30 个最多的 */
    fprintf(stderr, "HOT: CPU1 TB 直方图（top 30）\n");
    for (int rank = 0; rank < 30; rank++) {
        uint64_t best = 0, bi = 0;
        for (int i = 0; i < NBUCKET; i++)
            if (cnt[i] > best) { best = cnt[i]; bi = i; }
        if (!best) break;
        fprintf(stderr, "   %2d  0x%" PRIx64 "  x%" PRIu64 "\n",
                rank+1, key[bi], best);
        cnt[bi] = 0;
    }
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    (void)info; (void)argc; (void)argv;
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
    qemu_plugin_register_atexit_cb(id, fini, NULL);
    return 0;
}
