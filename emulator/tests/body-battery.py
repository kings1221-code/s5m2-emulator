#!/usr/bin/env python3
"""Compare the two body battery inputs as read by the V3.7 power tasks."""

import argparse
from pathlib import Path
import tempfile

from s5m2_qtest import DEFAULT_QEMU, machine


def check(q, expected):
    q('writel 0x0dff5000 0x104')  # Start a SoC ADC2 conversion.
    soc = q('readl 0x0dff5018')

    # Read all 16 big-endian ADC words in the UART5 sub-controller reply.
    for byte in (0x4c, 1, 0, 0, 0, 0, 0, 0):
        q(f'writeb 0x0e700054 {byte}')
    assert q('readb 0x0e70005f') == 36
    reply = bytes(q('readb 0x0e700054') for _ in range(36))
    assert reply[0] == 0x4c
    body = int.from_bytes(reply[7:9], 'big')
    grip = int.from_bytes(reply[17:19], 'big')
    assert body <= 0xfff and grip == 0, (body, grip)
    assert soc == body * 271 // 1000 == expected, (soc, body, expected)
    print(f'SoC ADC2={soc}, Micon ADC3={body}, grip={grip}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, default=DEFAULT_QEMU)
    args = parser.parse_args()
    for sample in (None, 0, 800, 1023):
        env = {'S5M2_MICON': '1'}
        if sample is not None:
            env['S5M2_BATTERY_ADC'] = str(sample)
        with tempfile.TemporaryDirectory() as tmp:
            with machine(args.qemu.resolve(), Path(tmp), env) as (q, qmp):
                check(q, 840 if sample is None else sample)
