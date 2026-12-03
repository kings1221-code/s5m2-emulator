#!/usr/bin/env python3
"""Check that a staged RTOS payload leaves DDR writable when RAM covers it."""

from pathlib import Path
from tempfile import TemporaryDirectory

from s5m2_qtest import DEFAULT_QEMU, machine


PAYLOAD_SOURCE = 0x42D0E0000


if __name__ == '__main__':
    for ram_size, expected in [('4041M', 0xabcd), ('512M', 0x0010)]:
        with TemporaryDirectory() as directory:
            with machine(DEFAULT_QEMU, Path(directory), ram_size=ram_size) as (q, _):
                assert q(f'readw {PAYLOAD_SOURCE:#x}') == 0x0010
                q(f'writew {PAYLOAD_SOURCE:#x} 0xabcd')
                assert q(f'readw {PAYLOAD_SOURCE:#x}') == expected
    print('The RTOS payload uses writable DDR when mapped and ROM with smaller RAM.')
