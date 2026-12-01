/*
 * tbwatch —— 只打印指定地址范围内的翻译块「执行」事件。
 *
 * 为什么需要它：`-d in_asm` 在翻译时打印，不是每次执行都打印，
 * 用它推断控制流会得出错误结论；gdbstub 的断点在 SMP 下接受但永不触发。
 * TCG plugin 的 exec 回调是真正挂在执行路径上的。
 *
 * 用法：
 *   qemu-system-aarch64 ... \
 *     -plugin ./work/plugins/tbwatch.so,lo=0x10f900000,hi=0x10fa00000
 *
 * 输出（stderr）：
 *   TB <n> cpu=<c> vaddr=0x... ninsn=<k>
 */
#include <glib.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

static uint64_t watch_lo;
static uint64_t watch_hi;
static uint64_t tb_count;
static uint64_t trans_count;
static uint64_t cpu_hits[64];
static uint64_t sample[24];
static int nsample;
typedef struct {
    uint64_t pc;
    size_t insns;
} WatchedBlock;

static GMutex stats_lock;
static GPtrArray *blocks;

static void tb_exec(unsigned int cpu_index, void *udata)
{
    const WatchedBlock *block = udata;

    g_mutex_lock(&stats_lock);
    tb_count++;
    if (cpu_index < 64) {
        cpu_hits[cpu_index]++;
    }
    fprintf(stderr, "TB %" PRIu64 " cpu=%u vaddr=0x%" PRIx64 " ninsn=%zu\n",
            tb_count, cpu_index, block->pc, block->insns);
    g_mutex_unlock(&stats_lock);
}

/* QEMU discards the translated callbacks when it flushes the code cache. */
static void flush_cb(qemu_plugin_id_t id)
{
    g_mutex_lock(&stats_lock);
    g_ptr_array_set_size(blocks, 0);
    g_mutex_unlock(&stats_lock);
}

static void atexit_cb(qemu_plugin_id_t id, void *udata)
{
    g_mutex_lock(&stats_lock);
    fprintf(stderr, "tbwatch: 统计 翻译次数=%" PRIu64 " 执行命中=%" PRIu64 "\n",
            trans_count, tb_count);
    fprintf(stderr, "tbwatch: 地址样本:");
    for (int i = 0; i < nsample; i++) {
        fprintf(stderr, " 0x%" PRIx64, sample[i]);
    }
    fprintf(stderr, "\n");
    for (int i = 0; i < 64; i++) {
        if (cpu_hits[i]) {
            fprintf(stderr, "tbwatch:   cpu%d 命中 %" PRIu64 "\n", i, cpu_hits[i]);
        }
    }
    g_ptr_array_free(blocks, TRUE);
    g_mutex_unlock(&stats_lock);
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t va = qemu_plugin_tb_vaddr(tb);

    g_mutex_lock(&stats_lock);
    trans_count++;
    if (nsample < 24 && (trans_count % 1500) == 0) {
        sample[nsample++] = va;
    }
    if (va < watch_lo || va >= watch_hi) {
        g_mutex_unlock(&stats_lock);
        return;
    }
    /* The translation handle is valid only inside this callback. */
    WatchedBlock *block = g_new(WatchedBlock, 1);
    block->pc = va;
    block->insns = qemu_plugin_tb_n_insns(tb);
    g_ptr_array_add(blocks, block);
    g_mutex_unlock(&stats_lock);
    qemu_plugin_register_vcpu_tb_exec_cb(tb, tb_exec,
                                         QEMU_PLUGIN_CB_NO_REGS, block);
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    int i;

    for (i = 0; i < argc; i++) {
        if (strncmp(argv[i], "lo=", 3) == 0) {
            watch_lo = strtoull(argv[i] + 3, NULL, 0);
        } else if (strncmp(argv[i], "hi=", 3) == 0) {
            watch_hi = strtoull(argv[i] + 3, NULL, 0);
        }
    }
    if (!watch_lo || !watch_hi || watch_hi <= watch_lo) {
        fprintf(stderr, "tbwatch: 需要 lo= 和 hi=（hi > lo）\n");
        return -1;
    }
    blocks = g_ptr_array_new_with_free_func(g_free);
    qemu_plugin_register_flush_cb(id, flush_cb);
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
    qemu_plugin_register_atexit_cb(id, atexit_cb, NULL);
    fprintf(stderr, "tbwatch: 监视 0x%" PRIx64 " .. 0x%" PRIx64 "\n",
            watch_lo, watch_hi);
    return 0;
}
