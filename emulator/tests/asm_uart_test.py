#!/usr/bin/env python3
"""Hand-assemble an AArch64 payload that talks to the s5m2 usio_uart.

It writes characters straight to the console port's data register
(0xE700070 + 4), exactly like the mainline driver's console_putchar:

    while (!(readb(SSR) & TDRE)) cpu_relax();
    writew(c, DR);

Our model always reports TDRE, so no polling loop is required.  A semihosting
exit follows so the run terminates cleanly.

If this prints through -serial / stderr, the UART model and its interrupt-free
transmit path are both working.
"""
import struct
import sys

BASE = 0x403880000
UART = 0x0E700070           # serial1 -> /soc/usio_uart@e700070
TEXT = b"UART MODEL OK\r\n"


def movz_x(rd, imm16, lsl=0):
    assert 0 <= imm16 < 65536
    hw = lsl // 16
    return 0xD2800000 | (hw << 21) | (imm16 << 5) | rd


def movz_w(rd, imm16):
    return 0x52800000 | (imm16 << 5) | rd


def add_imm(rd, rn, imm12):
    return 0x91000000 | (imm12 << 10) | (rn << 5) | rd


def strh_imm(rt, rn, off):
    assert off % 2 == 0
    return 0x79000000 | ((off // 2) << 10) | (rn << 5) | rt


def hlt(imm16):
    return 0xD4400000 | (imm16 << 5)


def adr(rd, byte_off):
    imm = byte_off
    immlo = imm & 3
    immhi = (imm >> 2) & 0x7FFFF
    return (0x10000000 | (immlo << 29) | (immhi << 5) | rd) & 0xFFFFFFFF


def wfe():
    return 0xD503205F


def build():
    ins = []
    # x0 = UART base
    ins.append(movz_x(0, UART >> 16, 16))    # 0x0E70 << 16 = 0x0E700000
    ins.append(add_imm(0, 0, UART & 0xFFFF))  # + 0x0070
    # emit each character as a halfword store to DR (offset 4)
    for ch in TEXT:
        ins.append(movz_w(1, ch))
        ins.append(strh_imm(1, 0, 4))
    # semihosting exit with an {reason, subcode} block
    exit_ins = len(ins) + 1                  # index of the ADR below
    ins.append(movz_w(0, 0x18))              # SYS_EXIT
    ins.append(0)                            # placeholder ADR
    ins.append(hlt(0xF000))
    ins.append(wfe())                        # park
    ins.append(0)                            # placeholder B

    code_len = len(ins) * 4
    exit_off = (code_len + 7) & ~7

    ins[exit_ins] = adr(1, exit_off - exit_ins * 4)
    ins[-1] = 0x14000000 | (((-4) >> 2) & 0x3FFFFFF)   # b .-4

    data = struct.pack("<QQ", 0x20026, 0)
    code = b"".join(struct.pack("<I", w) for w in ins)
    pad = exit_off - code_len
    return code + b"\x00" * pad + data, ins, exit_off


if __name__ == "__main__":
    blob, ins, exit_off = build()
    out = sys.argv[1] if len(sys.argv) > 1 else "uart_test.bin"
    open(out, "wb").write(blob)
    print(f"wrote {out}: {len(blob)} bytes, {len(ins)} instructions, "
          f"exit block @ +0x{exit_off:X}")
