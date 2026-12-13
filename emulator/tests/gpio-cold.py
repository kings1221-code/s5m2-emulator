#!/usr/bin/env python3
"""QTest for the S5M2 gpio-cold model."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

from s5m2_qtest import DEFAULT_QEMU, machine


def check(q, qmp):
    def read(addr):
        return q(f'readl {addr:#x}')

    def write(addr, value):
        q(f'writel {addr:#x} {value:#x}')

    p = 0x0d151000
    assert read(p + 0x1c) == 0xff9
    assert read(p + 0x30) == 0xf7f
    assert read(p + 0x330) == 0xbb
    assert read(p + 0x430) == 0x33
    for offset in (0x11c, 0x130, 0x21c, 0x230, 0x31c, 0x41c):
        assert read(p + offset) == 0
    write(p + 0x330, 0xffff)
    assert read(p + 0x330) == 0xbb
    write(p + 0x330, 0x00110000)
    assert read(p + 0x330) == 0xaa
    write(p + 0x330, 0x00110001)
    assert read(p + 0x330) == 0xab
    write(p + 0x130, 0x00040004)
    assert read(p + 0x30) == 0xf7b
    write(p + 0x30, 0x00040004)
    assert read(p + 0x30) == 0xf7f
    write(p + 0x130, 0x00040000)
    assert read(p + 0x130) == 0
    write(p + 0x21c, 0x00800080)
    write(p + 0x21c, 0x00800000)
    assert read(p + 0x21c) == 0
    write(p + 0x430, 0x00010000)
    assert read(p + 0x430) == 0x32
    qmp('system_reset')
    assert read(p + 0x330) == 0xbb
    assert read(p + 0x430) == 0x33


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, default=DEFAULT_QEMU)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        env = {'S5M2_LOADER1_BOARD': '1', 'S5M2_KEYS': '1'}
        with machine(args.qemu.resolve(), Path(tmp), env) as clients:
            check(*clients)
    print('PASS gpio-cold')
