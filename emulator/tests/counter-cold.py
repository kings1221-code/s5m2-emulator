#!/usr/bin/env python3
"""QTest for the S5M2 counter-cold model."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

from s5m2_qtest import DEFAULT_QEMU, machine


def check(q, qmp):
    def read(addr):
        return q(f'readl {addr:#x}')

    def write(addr, value):
        q(f'writel {addr:#x} {value:#x}')

    base = 0x0d140000

    def count():
        return read(base + 8) | (read(base + 12) << 32)

    qmp('cont')
    # QEMU 9.2.4 advances virtual time only with a pending deadline.
    # Arm an unrelated 10 ms one-shot, beyond the entire test interval.
    write(0x0e000078, 269999)
    write(0x0e000070, 0x100b)
    assert q('clock_step 1000000') == 1000000
    assert read(base) == count() == read(base + 0x20) == 0
    write(base + 0x20, 24000000)
    assert read(base + 0x20) == 24000000
    write(base, 3)
    q('clock_step 1000000')
    assert count() == 24000
    write(base, 0)
    q('clock_step 1000000')
    assert count() == 24000
    write(base + 8, 0xfffffff0)
    write(base + 12, 2)
    write(base, 3)
    q('clock_step 1000')
    assert count() == 0x300000008
    write(base, 0)
    for offset in (8, 12, 0x20):
        write(base + offset, 0)
    assert count() == read(base + 0x20) == 0
    write(base, 3)
    q('clock_step 1000')
    qmp('system_reset')
    assert read(base) == count() == read(base + 0x20) == 0


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, default=DEFAULT_QEMU)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        env = {'S5M2_LOADER1_BOARD': '1'}
        with machine(args.qemu.resolve(), Path(tmp), env) as clients:
            check(*clients)
    print('PASS counter-cold')
