/* multi.c —— 对若干 TB 入口采样 x30/sp/内存，判断 LR 何时变 0 */
#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

static const uint64_t WATCH[] = {
    0x10F958CA0ULL,   /* 包装函数入口：存 LR 之前 */
    0x10F958CB4ULL,   /* 存 LR 之后、save 返回后 */
    0x10F958D04ULL,   /* 取 LR 之前 */
};
#define NW (sizeof(WATCH)/sizeof(WATCH[0]))
static int cnt[NW];

static void cb(unsigned int cpu_index, void *udata)
{
    int idx = (int)(uintptr_t)udata;
    if (cnt[idx] >= 2) return;
    cnt[idx]++;
    GArray *regs = qemu_plugin_get_registers();
    if (!regs) return;
    uint64_t x30 = 0, sp = 0, x29 = 0;
    for (guint i = 0; i < regs->len; i++) {
        qemu_plugin_reg_descriptor *d =
            &g_array_index(regs, qemu_plugin_reg_descriptor, i);
        if (!d->name) continue;
        GByteArray *b = g_byte_array_new();
        if (qemu_plugin_read_register(d->handle, b) == 8) {
            uint64_t v; memcpy(&v, b->data, 8);
            if (!strcmp(d->name,"x30")) x30 = v;
            else if (!strcmp(d->name,"sp")) sp = v;
            else if (!strcmp(d->name,"x29")) x29 = v;
        }
        g_byte_array_free(b, TRUE);
    }
    g_array_free(regs, TRUE);
    /* 读 [sp+0x10] 处的 8 字节 */
    GByteArray *mem = g_byte_array_new();
    uint64_t slot = 0;
    if (qemu_plugin_read_memory_vaddr(sp + 0x10, mem, 8) && mem->len >= 8) {
        memcpy(&slot, mem->data, 8);
    }
    g_byte_array_free(mem, TRUE);
    fprintf(stderr, "S: cpu=%u 到 0x%011" PRIX64 "  x30=0x%" PRIx64
                    "  sp=0x%" PRIx64 "  [sp+0x10]=0x%" PRIx64 "\n",
            cpu_index, WATCH[idx], x30, sp, slot);
    (void)x29;
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t pc = qemu_plugin_tb_vaddr(tb);
    for (unsigned k = 0; k < NW; k++) {
        if (pc == WATCH[k]) {
            qemu_plugin_register_vcpu_tb_exec_cb(tb, cb,
                                                 QEMU_PLUGIN_CB_R_REGS,
                                                 (void *)(uintptr_t)k);
        }
    }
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
