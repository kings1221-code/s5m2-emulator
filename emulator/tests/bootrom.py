#!/usr/bin/env python3
"""Exercise the optional Mask Boot ROM mapping with synthetic input."""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from s5m2_qtest import DEFAULT_QEMU, machine


SIZE = 256 * 1024
MIRROR = 0x08000000
FIRST = 0x12345678
LAST = 0x9abcdef0


def check_mapping(directory, *, size=None):
    env = {'S5M2_LOADER1_BOARD': '1'}
    if size is not None:
        image = bytearray(size)
        image[:4] = FIRST.to_bytes(4, 'little')
        image[-4:] = LAST.to_bytes(4, 'little')
        path = directory / 'bootrom.bin'
        path.write_bytes(image)
        env['S5M2_BOOTROM'] = str(path)
    with machine(DEFAULT_QEMU, directory, env) as (q, qmp):
        for start in (0, MIRROR):
            assert q(f'readl {start:#x}') == (FIRST if size else 0)
            assert q(f'readl {start + SIZE - 4:#x}') == (LAST if size == SIZE else 0)
        if size is not None:
            assert q(f'readl {size - 4:#x}') == q(f'readl {MIRROR + size - 4:#x}') == LAST
            q('writel 0x0 0')
            q(f'writel {MIRROR:#x} 0')
            assert q('readl 0x0') == q(f'readl {MIRROR:#x}') == FIRST
            qmp('system_reset')
            assert q('readl 0x0') == q(f'readl {MIRROR:#x}') == FIRST


def check_invalid(path, error):
    env = {key: value for key, value in os.environ.items() if not key.startswith('S5M2_')}
    env['S5M2_BOOTROM'] = str(path)
    result = subprocess.run([DEFAULT_QEMU, '-M', 's5m2', '-S', '-display', 'none',
                             '-monitor', 'none', '-serial', 'none'],
                            env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0 and error in result.stderr, result.stderr


if __name__ == '__main__':
    for size in (None, 0x1566d, SIZE):
        with TemporaryDirectory() as temp:
            check_mapping(Path(temp), size=size)
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        image = directory / 'invalid.bin'
        for size in (0, SIZE + 1):
            image.write_bytes(bytes(size))
            check_invalid(image, 'must contain 1 to 262144 bytes')
        check_invalid(directory / 'missing.bin', 'cannot open S5M2_BOOTROM')
        check_invalid(directory, 'cannot read S5M2_BOOTROM')
    print('Boot ROM aliases, write protection, reset and invalid inputs passed.')
