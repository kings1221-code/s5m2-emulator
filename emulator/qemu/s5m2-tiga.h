/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_ARM_S5M2_TIGA_H
#define HW_ARM_S5M2_TIGA_H

#include "exec/memory.h"
#include "hw/irq.h"

/* CODEC_TIGA (GAIACDC) MMIO: 0x17140000..0x17150200 (page-aligned to 0x11000) */
#define S5M2_TIGA_BASE      0x17140000ULL
#define S5M2_TIGA_SIZE      0x11000
#define S5M2_TIGA_SPI_BASE  343
#define S5M2_TIGA_NUM_IRQS  5

typedef struct S5M2Tiga {
    MemoryRegion mmio;
    /* SPI 343..347 (INTID 0x177..0x17B): CODEC_TIGA IRQ #0..#4 */
    qemu_irq irq[S5M2_TIGA_NUM_IRQS];
    uint8_t regs[S5M2_TIGA_SIZE];
    uint32_t irq_status[S5M2_TIGA_NUM_IRQS];
    bool boot_done;
    bool usc_enabled;
    bool ume_enabled;
    bool trace;
    unsigned trace_count;
    unsigned trace_limit;
} S5M2Tiga;

void s5m2_tiga_init(S5M2Tiga *tiga, Object *owner,
                    MemoryRegion *sysmem, hwaddr base,
                    qemu_irq irqs[S5M2_TIGA_NUM_IRQS]);
void s5m2_tiga_raise_irq(S5M2Tiga *tiga, unsigned idx, uint32_t status_bits);

#endif
