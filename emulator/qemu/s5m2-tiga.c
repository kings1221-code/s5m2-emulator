/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Minimal CODEC_TIGA (GAIACDC) device model for Panasonic LUMIX DC-S5M2.
 *
 * Covers 0x17140000..0x17150200 (backed by a 0x11000-byte register store)
 * and wires GIC SPI 343..347 (INTID 0x177..0x17B).
 *
 * B1 minimal semantics:
 *  - Read/write backing store supporting 1/2/4/8-byte little-endian accesses
 *    (0x17140402 is accessed as 16-bit by firmware).
 *  - Immediate completion for boot command (0x17142048 = 0xf2d3) and
 *    sub-block enables (USC 0x17148010 = 0x1, UME 0x171441a0 = 0x300).
 *  - W1C behavior on known IRQ clear registers (Main 0x200c, USC 0x800c,
 *    UME 0x4004/4024/4044/4064/4084/4104/41a4/4204).
 */

#include "qemu/osdep.h"
#include "s5m2-tiga.h"
#include "sysemu/reset.h"

#define TIGA_REG_TOP_CTRL       0x0400
#define TIGA_REG_MAIN_IRQ_EN    0x2008
#define TIGA_REG_MAIN_IRQ_CLR   0x200c
#define TIGA_REG_MAIN_BOOT_CMD  0x2048
#define TIGA_REG_UME_CTRL       0x400c
#define TIGA_REG_UME_ENABLE     0x41a0
#define TIGA_REG_USC_IRQ_EN     0x8008
#define TIGA_REG_USC_IRQ_CLR    0x800c
#define TIGA_REG_USC_ENABLE     0x8010

static inline uint32_t tiga_load32(const S5M2Tiga *t, hwaddr off)
{
    uint32_t v = 0;
    if (off + 4 <= S5M2_TIGA_SIZE) {
        memcpy(&v, &t->regs[off], 4);
    }
    return le32_to_cpu(v);
}

static inline void tiga_store32(S5M2Tiga *t, hwaddr off, uint32_t val)
{
    if (off + 4 <= S5M2_TIGA_SIZE) {
        uint32_t le = cpu_to_le32(val);
        memcpy(&t->regs[off], &le, 4);
    }
}

static bool tiga_is_ume_irq_clr(hwaddr off)
{
    switch (off) {
    case 0x4004:
    case 0x4024:
    case 0x4044:
    case 0x4064:
    case 0x4084:
    case 0x4104:
    case 0x41a4:
    case 0x4204:
        return true;
    default:
        return false;
    }
}

static void tiga_update_irq(S5M2Tiga *t, unsigned idx)
{
    if (idx < S5M2_TIGA_NUM_IRQS && t->irq[idx]) {
        qemu_set_irq(t->irq[idx], t->irq_status[idx] != 0 ? 1 : 0);
    }
}

void s5m2_tiga_raise_irq(S5M2Tiga *t, unsigned idx, uint32_t status_bits)
{
    if (idx >= S5M2_TIGA_NUM_IRQS) {
        return;
    }
    t->irq_status[idx] |= status_bits;
    tiga_update_irq(t, idx);
}

static void tiga_trace(S5M2Tiga *t, const char *dir, hwaddr off,
                       uint64_t val, unsigned size, const char *note)
{
    if (!t->trace || t->trace_count >= t->trace_limit) {
        return;
    }
    t->trace_count++;
    if (note) {
        fprintf(stderr, "TIGA %s +0x%05" HWADDR_PRIx " (%uB) = 0x%" PRIx64 " [%s]\n",
                dir, off, size, val, note);
    } else {
        fprintf(stderr, "TIGA %s +0x%05" HWADDR_PRIx " (%uB) = 0x%" PRIx64 "\n",
                dir, off, size, val);
    }
}

static uint64_t tiga_read(void *opaque, hwaddr off, unsigned size)
{
    S5M2Tiga *t = opaque;
    uint64_t val = 0;

    if (off + size > S5M2_TIGA_SIZE) {
        return 0;
    }

    for (unsigned i = 0; i < size; i++) {
        val |= ((uint64_t)t->regs[off + i]) << (i * 8);
    }

    tiga_trace(t, "R", off, val, size, NULL);
    return val;
}

static void tiga_write(void *opaque, hwaddr off, uint64_t val, unsigned size)
{
    S5M2Tiga *t = opaque;
    const char *note = NULL;

    if (off + size > S5M2_TIGA_SIZE) {
        return;
    }

    /* W1C IRQ clear registers (32-bit aligned writes) */
    if (size == 4 && off == TIGA_REG_MAIN_IRQ_CLR) {
        uint32_t cur = tiga_load32(t, off);
        cur &= ~(uint32_t)val;
        tiga_store32(t, off, cur);
        t->irq_status[0] &= ~(uint32_t)val;
        tiga_update_irq(t, 0);
        tiga_trace(t, "W", off, val, size, "W1C main irq");
        return;
    }
    if (size == 4 && off == TIGA_REG_USC_IRQ_CLR) {
        uint32_t cur = tiga_load32(t, off);
        cur &= ~(uint32_t)val;
        tiga_store32(t, off, cur);
        t->irq_status[1] &= ~(uint32_t)val;
        t->irq_status[2] &= ~(uint32_t)val;
        tiga_update_irq(t, 1);
        tiga_update_irq(t, 2);
        tiga_trace(t, "W", off, val, size, "W1C usc irq");
        return;
    }
    if (size == 4 && tiga_is_ume_irq_clr(off)) {
        uint32_t cur = tiga_load32(t, off);
        cur &= ~(uint32_t)val;
        tiga_store32(t, off, cur);
        t->irq_status[2] &= ~(uint32_t)val;
        t->irq_status[3] &= ~(uint32_t)val;
        t->irq_status[4] &= ~(uint32_t)val;
        tiga_update_irq(t, 2);
        tiga_update_irq(t, 3);
        tiga_update_irq(t, 4);
        tiga_trace(t, "W", off, val, size, "W1C ume irq");
        return;
    }

    /* Default backing-store write */
    for (unsigned i = 0; i < size; i++) {
        t->regs[off + i] = (uint8_t)((val >> (i * 8)) & 0xffU);
    }

    /* Immediate completion semantics for B1 */
    if (off == TIGA_REG_TOP_CTRL && (val & 0x10U) != 0) {
        /* Top start/kick bit auto-clears upon immediate completion */
        t->regs[off] &= (uint8_t)~0x10U;
        note = "top kick complete";
    } else if (size == 4 && off == TIGA_REG_MAIN_BOOT_CMD &&
               (uint32_t)val == 0xf2d3U) {
        t->boot_done = true;
        if (tiga_load32(t, TIGA_REG_MAIN_IRQ_EN) != 0) {
            tiga_store32(t, TIGA_REG_MAIN_IRQ_CLR,
                         tiga_load32(t, TIGA_REG_MAIN_IRQ_CLR) | 1U);
            s5m2_tiga_raise_irq(t, 0, 1U);
        }
        note = "boot cmd 0xf2d3 complete";
    } else if (size == 4 && off == TIGA_REG_USC_ENABLE &&
               ((uint32_t)val & 0x1U) != 0) {
        t->usc_enabled = true;
        if (tiga_load32(t, TIGA_REG_USC_IRQ_EN) != 0) {
            tiga_store32(t, TIGA_REG_USC_IRQ_CLR,
                         tiga_load32(t, TIGA_REG_USC_IRQ_CLR) | 1U);
            s5m2_tiga_raise_irq(t, 1, 1U);
        }
        note = "usc enable 0x1 complete";
    } else if (size == 4 && off == TIGA_REG_UME_ENABLE &&
               (uint32_t)val == 0x300U) {
        /* Boot-time UME enable completes immediately without asserting SPI 345
         * (empirical: TIGA_ISR_2 / SPI 345 polls USC +0x8004/+0x8800). */
        t->ume_enabled = true;
        note = "ume enable 0x300 complete";
    }

    tiga_trace(t, "W", off, val, size, note);
}

static const MemoryRegionOps tiga_ops = {
    .read = tiga_read,
    .write = tiga_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 8 },
    .impl  = { .min_access_size = 1, .max_access_size = 8 },
};

static void tiga_reset(void *opaque)
{
    S5M2Tiga *t = opaque;

    memset(t->regs, 0, sizeof(t->regs));
    memset(t->irq_status, 0, sizeof(t->irq_status));
    t->boot_done = false;
    t->usc_enabled = false;
    t->ume_enabled = false;
    for (unsigned i = 0; i < S5M2_TIGA_NUM_IRQS; i++) {
        if (t->irq[i]) {
            qemu_set_irq(t->irq[i], 0);
        }
    }
}

void s5m2_tiga_init(S5M2Tiga *t, Object *owner, MemoryRegion *sysmem,
                    hwaddr base, qemu_irq irqs[S5M2_TIGA_NUM_IRQS])
{
    for (unsigned i = 0; i < S5M2_TIGA_NUM_IRQS; i++) {
        t->irq[i] = irqs[i];
    }
    t->trace = getenv("S5M2_CODEC_TRACE") != NULL ||
               getenv("S5M2_TIGA_TRACE") != NULL;
    t->trace_limit = getenv("S5M2_CODEC_TRACE_MAX") ?
                     (unsigned)atoi(getenv("S5M2_CODEC_TRACE_MAX")) : 20000;

    memory_region_init_io(&t->mmio, owner, &tiga_ops, t, "s5m2.tiga",
                          S5M2_TIGA_SIZE);
    memory_region_add_subregion_overlap(sysmem, base, &t->mmio, 1);
    qemu_register_reset(tiga_reset, t);
}
