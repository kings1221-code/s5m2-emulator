#!/usr/bin/env python3
"""Exercise the S5M2 JPEG DMA, byte counter, table interrupt and native decoder."""

import argparse
from pathlib import Path
import random
import tempfile

from s5m2_qtest import DEFAULT_QEMU, machine


def check(q):
    base = 0x16e20000
    y, c, stream = 0x404100000, 0x404200000, 0x404300000
    width, height, stride = 32, 16, 48

    def reg(offset, value=None):
        if value is None:
            return q(f'readl {base + offset:#x}')
        q(f'writel {base + offset:#x} {value:#x}')

    def read(address, length):
        return q(f'read {address:#x} {length}').to_bytes(length, 'big')

    def write(address, data):
        for offset in range(0, len(data), 1024):
            chunk = data[offset:offset + 1024]
            q(f'write {address + offset:#x} {len(chunk)} 0x{chunk.hex()}')

    def start(blocks, table_irq=True):
        reg(4, 1 << 31)
        for offset, value in (
            (0, 0x31), (0xc, 0x14), (0x10, 0x3c), (0x1c, width), (0x18, height),
            (0x408, 0x10000), (0x410, stride), (0x414, stride),
            (0x418, width), (0x41c, height), (0x430, y >> 4), (0x434, c >> 4),
            (0x440, stream >> 4), (0x458, blocks), (0x484, 0xc4d000),
            (0x28, 0x10 if table_irq else 0), (0x400, 0x400c), (4, 1),
        ):
            reg(offset, value)
        assert reg(0x480) == 0 and reg(0x20) == 0, 'DMA ran before input start'

    # Two uniform 16x16 areas with opposing chroma, and poisoned row padding.
    write(y, (bytes([76]) * 16 + bytes([29]) * 16 + b'\xff' * 16) * height)
    write(c, (bytes([85, 255]) * 8 + bytes([255, 107]) * 8 + b'\xff' * 16) * height)
    untouched = b'\xcd' * 2064
    write(stream, untouched)
    start(4)
    reg(0x404, 0x400d)
    assert reg(0x2c) == 0x10 and reg(0x480) == 1 << 27
    assert q('readl 0xd000090') & 1 << 24 and q('readl 0xd000210') & 1 << 24
    assert read(stream, len(untouched)) == untouched

    # Natural-order data packed in the native register byte order.
    for table, values in enumerate((bytes(range(1, 65)), bytes([9]) * 64)):
        for i in range(0, 64, 4):
            reg(0x100 + table * 64 + i, int.from_bytes(values[i:i + 4], 'big'))
    reg(0x2c, 0)
    count = reg(0x20) - 8
    assert 512 < count < 2048 and reg(0x480) == 0x0c00d000
    assert reg(0x470) == reg(0x474) == height
    data = read(stream, len(untouched))
    assert data[count:] == untouched[count:]
    assert data[:2] == b'\xff\xd8' and data[count - 2:count] == b'\xff\xd9'
    offset = 2
    headers = {}
    while data[offset + 1] != 0xda:
        assert data[offset] == 0xff
        length = int.from_bytes(data[offset + 2:offset + 4], 'big')
        assert 2 <= length <= count - offset - 2
        headers.setdefault(data[offset + 1], []).append(data[offset + 4:offset + length + 2])
        offset += length + 2
    assert headers[0xdb][0][:7] == bytes([0, 1, 2, 9, 17, 10, 3])
    assert headers[0xdb][1] == b'\x01' + b'\x09' * 64
    assert 0xc4 in headers
    assert headers[0xc0] == [bytes.fromhex('080010002003012100021101031101')]
    reg(0x2c, 0)
    reg(0x480, 1 << 15)
    assert reg(0x480) == (1 << 14) | (1 << 12)
    reg(0x480, 1 << 14)
    assert reg(0x480) == 1 << 12
    reg(0x480, 1 << 12)
    assert reg(0x480) == 0

    # The stock driver updates DMA settings using a read-modify-write before
    # it arms the next request. That update must leave the stream untouched.
    write(stream, untouched)
    reg(0x404, reg(0x404) & ~3 | 1)
    assert reg(0x404) == 0x0d and reg(0x400) == 0x0c
    assert reg(0x480) == 0 and read(stream, len(untouched)) == untouched
    reg(0x400, 0x400c)
    reg(0x404, 0x400d)
    assert reg(0x2c) == 0x10
    reg(0x2c, 0)
    assert reg(0x20) == count + 8 and read(stream, count) == data[:count]

    # Decode the bytes through the separate native playback entry point.
    reg(4, 1 << 31)
    reg(0, 0x38)
    reg(4, 1)
    reg(0x404, 0x4000)
    assert reg(0x480) == 0x0a000000 and reg(0x1c) == width and reg(0x18) == height
    reg(0x2c, 0)
    reg(0x430, (y + 4096) >> 4)
    reg(0x434, (c + 4096) >> 4)
    reg(0x400, 0x4000)
    for row in (0, height - 1):
        luma = read(y + 4096 + row * stride, width)
        cbcr = read(c + 4096 + row * stride, width)
        assert abs(luma[7] - 76) <= 2 and abs(luma[23] - 29) <= 2
        assert max(abs(cbcr[i] - v) for i, v in [(6, 85), (7, 255), (22, 255), (23, 107)]) <= 3

    # NV12 chroma ends exactly at the DDR boundary after eight rows.
    # The bottom half has the opposite chroma, making vertical indexing visible.
    ram_end = 0x423700000
    chroma = bytearray()
    for row in range(height // 2):
        chroma.extend(bytes([85, 255] if row < height // 4 else [255, 107]) * (width // 2))
        if row != height // 2 - 1:
            chroma.extend(b'\xee' * (stride - width))
    source = ram_end - len(chroma)
    write(source, chroma)
    start(4, table_irq=False)
    reg(0, 0x32)
    reg(0x434, source >> 4)
    reg(0x404, 0x400d)
    assert reg(0x480) == 0x0c00d000 and reg(0x474) == height // 2
    reg(4, 1 << 31)
    reg(0, 0x38)
    reg(4, 1)
    reg(0x404, 0x4000)
    assert reg(0) & 7 == 2 and reg(0x480) == 0x0a000000
    reg(0x2c, 0)
    reg(0x430, (y + 4096) >> 4)
    reg(0x434, (c + 4096) >> 4)
    reg(0x400, 0x4000)
    for row, reference in ((0, (85, 255)), (height // 2 - 1, (255, 107))):
        sample = read(c + 4096 + stride * row + 6, 2)
        assert max(abs(a - b) for a, b in zip(sample, reference)) <= 3

    # Neither a one-block DMA overflow, a short pitch nor a truncated RAM
    # mapping may publish a partial frame or signal transfer completion.
    for label, blocks, override in (
        ('capacity', 1, None), ('pitch', 4, (0x410, 16)),
        ('input map', 4, (0x430, (ram_end - 16) >> 4)),
        ('output map', 4, (0x440, (ram_end - 16) >> 4)),
        ('MMIO source', 4, (0x434, base >> 4)),
    ):
        write(stream, untouched)
        edge = ram_end - 16
        write(edge, b'\xaa' * 16)
        start(blocks, table_irq=False)
        if override:
            reg(*override)
        reg(0x404, 0x400d)
        assert reg(0x480) == 0x20040000 and reg(0x20) == 0, label
        assert read(stream, len(untouched)) == untouched and read(edge, 16) == b'\xaa' * 16, label
        reg(0x480, 1 << 18)
        assert reg(0x480) == 0, label

    # CE_JPEG mode 1 / thinning 0 counts the same frame without stream DMA.
    # Cross several encoder buffer refills, then compare with a normal encode.
    noise = random.Random(1)
    width, height, stride = 256, 64, 256
    for plane in (y + 0x10000, c + 0x10000):
        write(plane, noise.randbytes(stride * height))
    start(128, table_irq=False)
    reg(0x430, (y + 0x10000) >> 4)
    reg(0x434, (c + 0x10000) >> 4)
    reg(0x404, 0x400d)
    encoded = reg(0x20) - 8
    assert encoded > 8192 and read(stream + encoded - 2, 2) == b'\xff\xd9'
    write(stream, untouched)
    for destination in (stream, 0):
        start(0, table_irq=False)
        reg(0x430, (y + 0x10000) >> 4)
        reg(0x434, (c + 0x10000) >> 4)
        reg(0x440, destination >> 4)
        reg(0x404, 0x400e)
        assert reg(0x20) == encoded and reg(0x470) == reg(0x474) == height
        assert reg(0x480) == 0x0c00c000 and read(stream, len(untouched)) == untouched

    # A count-only request must still validate its actual source.
    start(0, table_irq=False)
    reg(0x434, base >> 4)
    reg(0x404, 0x400e)
    assert reg(0x480) == 0x20040000 and reg(0x20) == 0

    # Quant tables survive a command reset and can be reused without an IRQ.
    width, height, stride = 32, 16, 48
    start(4, table_irq=False)
    reg(0x404, 0x400d)
    assert reg(0x20) == count + 8 and read(stream, count) == data[:count]
    return count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, default=DEFAULT_QEMU)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, machine(args.qemu.resolve(), Path(tmp)) as (q, _):
        size = check(q)
    print(f'PASS: {size} JPEG bytes, 4:2:2/4:2:0 colors, count-only length, DMA bounds and INTID 152')
