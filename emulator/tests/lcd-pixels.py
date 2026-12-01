#!/usr/bin/env python3
"""Verify S5M2 LCD register writes and scanout pixels with a paused QEMU.

Run after emulator/build.sh, or pass --qemu /path/to/qemu-system-aarch64.
The test generates its input in guest RAM and requires no firmware or SD image.
"""

import argparse
from pathlib import Path
import struct
import tempfile

from s5m2_qtest import DEFAULT_QEMU, machine


LCD = 0x16484000
DDR = 0x403700000
RAM_SIZE = 512 * 1024 * 1024
WIDTH, HEIGHT = 960, 640


def check_scanout(q, qmp, screenshot):
    def register(offset, value):
        q(f'writel {LCD + offset:#x} {value:#x}')

    def write(address, data):
        q(f'write {address:#x} {len(data)} 0x{data.hex()}')

    def expect_pixels(case, samples):
        qmp('screendump', filename=str(screenshot), format='ppm')
        header, dimensions, maximum, image = screenshot.read_bytes().split(b'\n', 3)
        if ((header, dimensions, maximum) != (b'P6', b'960 640', b'255')
                or len(image) != WIDTH * HEIGHT * 3):
            raise AssertionError(f'{case}: invalid LCD screenshot')
        for (x, y), expected in samples.items():
            offset = (WIDTH * y + x) * 3
            actual = tuple(image[offset:offset + 3])
            if actual != expected:
                raise AssertionError(f'{case} at ({x}, {y}): expected {expected}, got {actual}')

    osd, luma, chroma = 0x420000000, 0x418000000, 0x418100000
    osd_pitch = 4096
    # V3.7 LCD layer 6 is a premultiplied ARGB surface, scanned bottom-up.
    write(0x415cf28e0, struct.pack('<IIQIIIII', 0, 6, osd, osd_pitch, 0, 0, WIDTH, HEIGHT))
    for offset, address in ((0x210, luma), (0x230, chroma)):
        q(f'writeq {LCD + offset:#x} {address:#x}')
        if q(f'readq {LCD + offset:#x}') != address:
            raise AssertionError(f'64-bit bank address lost at {LCD + offset:#x}')

    register(0x100, 1)                   # Start the main input.
    register(0x1224, 1)                  # Start the LCD.
    register(0x208, (3 << 16) | 4)       # Four pixels across, three rows.
    register(0x250, 16)                  # Luma pitch in bytes.
    register(0x254, 20)                  # Interleaved 4:2:2 CbCr pitch.
    register(0x274, 2)                   # Skip the first pair in each source row.
    register(0x800, (4 << 16) | 6)       # Draw at LCD position (6, 4).
    for row in range(3):
        write(luma + 16 * row, bytes([20, 20, 50 + row, 51 + row, 52 + row, 53 + row]))
        write(chroma + 20 * row, bytes([0, 0, 128, 128, 128, 128]))
    write(osd + (959 - 5) * osd_pitch + 7 * 4, struct.pack('<I', 0x80800000))

    black = (0, 0, 0)
    expect_pixels('crop, pitch and OSD', {
        (5, 4): black, (6, 4): (50, 50, 50), (9, 6): (55, 55, 55),
        (10, 5): black, (7, 5): (154, 26, 26),
    })
    write(chroma + 20, bytes([0, 0, 255, 128, 128, 0]))
    expect_pixels('chroma pair order and clipping', {(6, 5): (51, 7, 255), (8, 5): (0, 144, 53)})

    register(0x274, 3)
    register(0x800, (639 << 16) | 958)
    expect_pixels('odd crop and bottom-right edge', {
        (958, 638): black, (957, 639): black, (958, 639): (51, 51, 51),
        (959, 639): (52, 52, 52),
    })
    register(0x274, 2)
    register(0x800, (4 << 16) | 6)

    inactive = {(6, 4): black, (7, 5): (128, 0, 0)}
    for case, offset, value in (
        ('input stopped', 0x100, 2), ('unsupported format', 0x200, 1),
        ('short luma pitch', 0x250, 3), ('short chroma pitch', 0x254, 2),
        ('LCD stopped', 0x1224, 0),
    ):
        original = q(f'readl {LCD + offset:#x}')
        register(offset, value)
        expect_pixels(case, inactive)
        register(offset, original)
    q(f'writeq {LCD + 0x210:#x} {DDR + RAM_SIZE - 5:#x}')
    expect_pixels('plane crosses DDR end', inactive)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, default=DEFAULT_QEMU,
                        help='path to the QEMU binary built with the s5m2 machine')
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix='lcd-pixels-', dir='/tmp') as tmp:
            directory = Path(tmp)
            env = {'S5M2_GPU_VG': 'gc355', 'S5M2_DISP': '1'}
            with machine(args.qemu.resolve(), directory, env) as (q, qmp):
                check_scanout(q, qmp, directory / 'lcd.ppm')
    except (OSError, RuntimeError) as error:
        parser.exit(1, f'LCD pixel test failed: {error}\n')
    print('PASS: LCD banks, crop, pitch, 4:2:2 color, OSD blend and DDR bounds.')


if __name__ == '__main__':
    main()
