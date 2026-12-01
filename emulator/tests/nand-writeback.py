#!/usr/bin/env python3
"""Check guest NAND page programs and block erases across QEMU exits."""

import argparse
from pathlib import Path
import tempfile

from s5m2_qtest import DEFAULT_QEMU, machine

NAND_SIZE = 0x20000 * 2112
RAW_BLOCK = 64 * 2112
WORD = 0x12345678


def check(q):
    # Program a page using the on-chip DMA buffer.
    q(f'writel 0x18000000 {WORD}')
    q('writel 0x19800008 0x18000000')
    q('writel 0x19800400 1')
    q('writel 0x19800404 0x00040000')
    q('writel 0x19800000 0x40202100')
    # Erase the next physical block.
    q('writel 0x19800004 64')
    q('writel 0x19800000 0x40001000')
    q('writel 0x19800004 0')
    q('writel 0x19800000 0x40202200')
    assert q('readl 0x18000000') == WORD


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, default=DEFAULT_QEMU)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        rtos = directory / 'rtos.bin'
        rtos.write_bytes(b'\x00')
        for writable in (False, True):
            nand = directory / 'nand.raw'
            with nand.open('wb') as stream:
                stream.write(b'\xff' * RAW_BLOCK + b'\x00' * RAW_BLOCK)
                stream.truncate(NAND_SIZE)
            env = {'S5M2_NAND_RAW': str(nand), 'S5M2_NAND_CMD': '1',
                   'S5M2_RTOS': str(rtos)}
            if writable:
                env['S5M2_NAND_WRITEBACK'] = '1'
            with machine(args.qemu.resolve(), directory, env) as (q, qmp):
                check(q)
                qmp('quit')
            with nand.open('rb') as stream:
                assert stream.read(4) == (WORD.to_bytes(4, 'little') if writable else b'\xff' * 4)
                stream.seek(RAW_BLOCK)
                assert stream.read(RAW_BLOCK) == bytes([255 if writable else 0]) * RAW_BLOCK
    print('NAND private writes and writeback OK')


if __name__ == '__main__':
    main()
