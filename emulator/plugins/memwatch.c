#include <stdio.h>
#include <inttypes.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

static int nreport;

static void vcpu_tb_exec(unsigned int cpu_index, void *udata)
{
    (void)udata;
    (void)cpu_index;
}

static void vcpu_insn_exec(unsigned int cpu_index, void *udata)
{
    uint64_t pc = (uint64_t)(uintptr_t)udata;
    (void)cpu_index;
    if ((pc == 0x40F988FACULL || pc == 0x40F988FA0ULL) && nreport < 8) {
        fprintf(stderr, "MEMW: pc=0x%" PRIx64 "\n", pc);
        nreport++;
    }
}

static void vcpu_tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    size_t n = qemu_plugin_tb_n_insns(tb);
    for (size_t i = 0; i < n; i++) {
        struct qemu_plugin_insn *insn = qemu_plugin_tb_get_insn(tb, i);
        uint64_t pc = qemu_plugin_insn_vaddr(insn);
        if (pc == 0x40F988FACULL || pc == 0x40F988FA0ULL ||
            pc == 0x40F989800ULL) {
            qemu_plugin_register_vcpu_insn_exec_cb(insn, vcpu_insn_exec,
                                                   QEMU_PLUGIN_CB_NO_REGS,
                                                   (void *)(uintptr_t)pc);
        }
    }
    (void)vcpu_tb_exec;
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    (void)info; (void)argc; (void)argv;
    qemu_plugin_register_vcpu_tb_trans_cb(id, vcpu_tb_trans);
    return 0;
}
