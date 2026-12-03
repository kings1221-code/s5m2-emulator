#!/usr/bin/env python3
"""Exercise the SD DDR bank switches through guest SMC and Loader1 MMIO."""

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time

from asm_boot_test import b_imm, movz_x, wfe
from s5m2_qtest import DEFAULT_QEMU, clients, connect

RESULT = 0x400100000
SECONDARY_ENTRY = 0x400200000
DDR = 0x400000000
BANK_SIZE = 0x80000000


def load_register(code, reg, value):
    code.append(movz_x(reg, value & 0xffff))
    for shift in (16, 32, 48):
        part = (value >> shift) & 0xffff
        if part:
            code.append(0xf2800000 | ((shift // 16) << 21) | (part << 5) | reg)


def kernel():
    code = []
    load_register(code, 5, RESULT)
    for index, (function, register, value) in enumerate((
        (0x8200c001, 0x140fc0d0, BANK_SIZE),  # UHS-I slot 1 upper bank.
        (0x8200c001, 0x140fc0f0, 0),          # UHS-I slot 2 lower bank.
        (0x8200c001, 0x140fc0f0, BANK_SIZE // 2),  # Reject unaligned banks.
        (0x84000000, 0, 0),                   # PSCI_VERSION still dispatched.
    )):
        load_register(code, 0, function)
        load_register(code, 1, register)
        load_register(code, 2, value)
        load_register(code, 3, 0)
        load_register(code, 4, 0xfffffffc0)
        code.extend((0xd4000003, 0xf90000a0 | (index << 10)))  # smc #0; str x0, [x5, #index*8]
    code.extend((wfe(), b_imm(-4)))

    return struct.pack(f'<{len(code)}I', *code)


def start_secondary():
    code = []
    load_register(code, 0, 0xc4000003)  # PSCI CPU_ON, AArch64
    load_register(code, 1, 1)
    load_register(code, 2, SECONDARY_ENTRY)
    load_register(code, 3, 0)
    code.extend((0xd4000003, wfe(), b_imm(-4)))
    return struct.pack(f'<{len(code)}I', *code)


def check(q, qmp, directory):
    result = directory / 'result.bin'
    expected = (0, 0, -2, 0x10001)
    qmp('cont')
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        qmp('pmemsave', val=RESULT, size=32, filename=str(result))
        values = struct.unpack('<4q', result.read_bytes())
        if values[-1] == expected[-1]:
            break
        time.sleep(.05)
    assert values == expected, values

    def windows():
        tree = qmp('human-monitor-command', **{'command-line': 'info mtree'})
        return {int(slot): int(start, 16) for slot, start in
                re.findall(r'alias sd([12])-ddr @system ([0-9a-f]+)-', tree)}

    assert windows() == {1: DDR + BANK_SIZE, 2: DDR}, windows()
    qmp('stop')
    assert q('readq 0x140fc0d0') == BANK_SIZE
    assert q('readq 0x140fc0f0') == 0
    q(f'writeq 0x140fc0f0 {BANK_SIZE:#x}')
    q('writeq 0x140fc0d0 0')
    assert windows() == {1: DDR, 2: DDR + BANK_SIZE}, windows()
    assert q('readq 0x140fc0f0') == BANK_SIZE
    assert q('readq 0x140fc0d0') == 0
    q('writel 0x140fc0f4 0x1')
    assert q('readq 0x140fc0f0') == (1 << 32) | BANK_SIZE
    assert windows() == {1: DDR, 2: DDR + BANK_SIZE}, windows()
    qmp('system_reset')
    assert windows() == {1: DDR, 2: DDR}, windows()
    assert q('readq 0x140fc0d0') == q('readq 0x140fc0f0') == 0


def exercise(qemu, secondary):
    dtb = Path(__file__).resolve().parents[2] / 'artifacts/ram/s5m2-real.dtb'
    env = {name: value for name, value in os.environ.items() if not name.startswith('S5M2_')}
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        (directory / 'kernel.bin').write_bytes(start_secondary() if secondary else kernel())
        for index in range(2):
            with (directory / f'sd{index}.raw').open('wb') as card:
                card.truncate(64 * 1024 * 1024)
        cmd = [str(qemu.resolve()), '-M', 's5m2', '-m', '4041M', '-S',
               '-kernel', 'kernel.bin', '-dtb', str(dtb), '-display', 'none',
               '-serial', 'none', '-monitor', 'none',
               '-qmp', 'unix:qmp.sock,server=on,wait=off',
               '-qtest', 'unix:qtest.sock,server=on,wait=off', '-qtest-log', os.devnull]
        if secondary:
            (directory / 'worker.bin').write_bytes(kernel())
            cmd += ['-smp', '4', '-device',
                    f'loader,file=worker.bin,addr={SECONDARY_ENTRY:#x},force-raw=on']
        for index in range(2):
            cmd.extend(('-drive', f'if=sd,index={index},file=sd{index}.raw,format=raw'))
        with subprocess.Popen(cmd, cwd=directory, env=env) as process:
            try:
                with ExitStack() as stack:
                    qmp_socket = connect(directory / 'qmp.sock', process, stack)
                    qtest = connect(directory / 'qtest.sock', process, stack)
                    q, qmp = clients(qmp_socket, qtest)
                    check(q, qmp, directory)
                    qmp('quit')
            finally:
                if process.poll() is None:
                    process.terminate()
    print(f'SD DMA windows and reset on CPU {int(secondary)} OK')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, default=DEFAULT_QEMU)
    args = parser.parse_args()
    for secondary in (False, True):
        exercise(args.qemu, secondary)


if __name__ == '__main__':
    main()
