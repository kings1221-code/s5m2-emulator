/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_ARM_S5M2_JPEG_H
#define HW_ARM_S5M2_JPEG_H

#include "exec/memory.h"
#include "hw/irq.h"

typedef struct S5M2Jpeg {
    MemoryRegion mmio;
    qemu_irq irq;
    uint32_t regs[0x4b4 / sizeof(uint32_t)];
    bool header_ready;
    bool quant_pending;
} S5M2Jpeg;

void s5m2_jpeg_init(S5M2Jpeg *jpeg, Object *owner, MemoryRegion *sysmem,
                    hwaddr base, qemu_irq irq);

#endif
