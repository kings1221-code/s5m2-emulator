#!/usr/bin/env python3
"""Check the V3.7 image pipeline's trigger fields and IEFW SRAM without firmware."""

import argparse
from pathlib import Path
import tempfile
import time

from s5m2_qtest import DEFAULT_QEMU, machine


def check(q, qmp):
    # Each pipe is readable. The third port broadcasts a command to both.
    def states(first):
        return tuple(q(f'readl {first + offset:#x}') for offset in (0, 0x1000))

    def expect(actual, expected, register):
        if actual != expected:
            raise AssertionError(f'{register:#x}: expected {expected}, got {actual}')

    triggers = [
        # First pipe register, start command, running status, stopped status.
        (0x16220800, 0x100, 0x100, 0x200),  # F_B2R bits 9:8
        (0x162C0004, 1, 3, 2),              # TDNR main
        (0x162C0804, 1, 1, 2),              # TDNR AutoKick
    ]
    for reg, start, active, idle in triggers:
        expect(states(reg), (idle, idle), reg)
        q(f'writel {reg:#x} {start:#x}')
        expect(states(reg), (active, idle), reg)
        q(f'writel {reg + 0x2000:#x} {start:#x}')
        expect(states(reg), (active, active), reg)
        q(f'writel {reg + 0x1000:#x} 0')
        expect(states(reg), (active, idle), reg)

    # V3.7 updates the mode fields with separate read/modify/write operations.
    # TDNRFRM preserves bit 8 and TDNRCTL preserves bits 0, 4 and 16.
    base = 0x162c0000
    q(f'writel {base + 0x40:#x} 0x100')
    mode = q(f'readl {base + 0x40:#x}')
    q(f'writel {base + 0x40:#x} {mode | 0x11:#x}')
    expect(states(base + 0x40), (0x111, 0), base + 0x40)
    q(f'writel {base + 0x44:#x} 0x10011')
    expect(states(base + 0x44), (0x10011, 0), base + 0x44)

    # The native str xN writes both halves, including address bits above 32.
    planes = (0x8aaba4100, 0x8ab30f100, 0)
    for i, address in enumerate(planes):
        reg = base + 0x160 + i * 8
        q(f'writeq {reg:#x} {address:#x}')
        expect(q(f'readq {reg:#x}'), address, reg)
        expect(q(f'readq {reg + 0x1000:#x}'), 0, reg + 0x1000)
    for reg, value in ((0x48, 0x06980bbc), (0x180, 0x12001200), (0x184, 0x100)):
        q(f'writel {base + 0x2000 + reg:#x} {value:#x}')
        expect(states(base + reg), (value, value), base + reg)
    q(f'writel {base + 0x0c:#x} 0x1111')
    q(f'writel {base + 0x10:#x} 0x1111')
    expect(states(base + 0x0c), (0x1111, 0), base + 0x0c)
    expect(states(base + 0x10), (0, 0), base + 0x10)

    zoom_ports = (0x17298090, 0x17298094, 0x17298098)
    for reg in zoom_ports:
        expect(q(f'readl {reg:#x}'), 0, reg)
        q(f'writel {reg:#x} 1')
        expect(q(f'readl {reg:#x}'), 1, reg)
    q('writel 0x17298094 0')
    expect(tuple(q(f'readl {reg:#x}') for reg in zoom_ports), (1, 0, 1), zoom_ports[0])

    qmp('system_reset')
    deadline = time.monotonic() + 5
    while states(0x162C0004) != (2, 2) and time.monotonic() < deadline:
        time.sleep(.02)
    for reg, _, _, idle in triggers:
        expect(states(reg), (idle, idle), reg)
    for reg in zoom_ports:
        expect(q(f'readl {reg:#x}'), 0, reg)

    for offset in (0x0c, 0x40, 0x44, 0x48, 0x160, 0x164, 0x168, 0x16c, 0x180, 0x184):
        expect(states(base + offset), (0, 0), base + offset)

    # Writes outside the SRAM window must not alias its first or final word.
    words = {0x0E200400: 0x2468ACE0, 0x0E200404: 0x6642, 0x0E2007FC: 0xDDBBFFAA}
    for reg, value in words.items():
        q(f'writel {reg:#x} {value:#x}')
    for reg in (0x0E2003FC, 0x0E200800):
        q(f'writel {reg:#x} 0x12345678')
    for reg, value in words.items():
        expect(q(f'readl {reg:#x}'), value, reg)


def check_sensor_flags(q, qmp):
    status = (0x16000100, 0x16000104, 0x16000164, 0x160001a0)
    # Firmware acknowledges these four sets of interrupt flags by writing ones.
    for reg in status:
        q(f'writel {reg:#x} 0xffffffff')
        assert q(f'readl {reg:#x}') == 0, f'W1C created status at {reg:#x}'

    qmp('cont')
    q('writel 0x16000160 0x101')
    q('writel 0x16000800 1')
    q('writel 0x16000900 1')
    q(f'clock_step {1_000_000_000 // 60}')
    sg = 0x16000164
    irq = 1 << (181 % 32)
    assert q(f'readl {sg:#x}') == 0x101
    assert q('readl 0xd000214') & irq
    q(f'writel {sg:#x} 0x1')
    assert q(f'readl {sg:#x}') == 0x100
    assert q('readl 0xd000214') & irq
    q(f'writel {sg:#x} 0x100')
    assert q('readl 0xd000214') & irq == 0
    assert all(q(f'readl {reg:#x}') == 0 for reg in status)


def check_buffer_readers(q, qmp):
    # V3.7's table gives 0x16688000 for category 9. Its observed buffer 0
    # uses the same trigger and three parameter words as category 1.
    first, last, cat9 = 0x16649000, 0x1664dc00, 0x16689000

    def words(base):
        return tuple(q(f'readl {base + i * 4:#x}') for i in range(4))

    idle = (2, 0, 0, 0)
    for base, params in ((first, (11, 12, 13)), (last, (21, 22, 23)),
                         (cat9, (31, 32, 33))):
        assert words(base) == idle, f'buffer reader {base:#x} is not idle'
        for i, value in enumerate(params, start=1):
            q(f'writel {base + i * 4:#x} {value}')

    q(f'writel {first:#x} 1')
    assert words(cat9) == (2, 31, 32, 33)
    q(f'writel {cat9:#x} 1')
    q(f'writel {cat9 + 12:#x} 34')
    assert words(cat9) == (3, 31, 32, 34)
    q(f'writel {cat9:#x} 0')
    assert words(cat9) == (2, 31, 32, 34)
    q(f'writel {cat9:#x} 1')

    # Only the four observed words are claimed by this device.
    region = '/machine/s5m2.addrconv-br9[0]'
    assert qmp('qom-get', path=region, property='addr') == cat9
    assert qmp('qom-get', path=region, property='size') == 16
    for addr in (cat9 - 4, cat9 + 16, cat9 + 0x400, cat9 + 0x2000):
        q(f'writel {addr:#x} 1')
        assert q(f'readl {addr:#x}') == 0, f'unexpected register at {addr:#x}'
    assert words(first) == (3, 11, 12, 13)
    assert words(last) == (2, 21, 22, 23)
    assert words(cat9) == (3, 31, 32, 34)

    qmp('system_reset')
    deadline = time.monotonic() + 5
    while q(f'readl {cat9:#x}') != 2 and time.monotonic() < deadline:
        time.sleep(.02)
    for base in (first, last, cat9):
        assert words(base) == idle, f'buffer reader {base:#x} did not reset'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, default=DEFAULT_QEMU)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='s5m2-isp-', dir='/tmp') as tmp:
        env = {'S5M2_ISP_EXPERIMENTAL': '1', 'S5M2_SENSOR_SYNC': '1'}
        with machine(args.qemu.resolve(), Path(tmp), env) as (q, qmp):
            check(q, qmp)
            check_buffer_readers(q, qmp)
            check_sensor_flags(q, qmp)
    print('PASS: F_B2R/TDNR triggers, frame configuration, zoom ports, reset, '
          'IEFW SRAM, buffer readers and sensor W1C.')


if __name__ == '__main__':
    main()
