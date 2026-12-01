#!/usr/bin/env python3
"""Hand-assemble a tiny AArch64 smoke-test payload for the s5m2 machine.

Why not clang: this host has no aarch64 ELF linker (Xcode ships only
llvm-objdump, and Homebrew's lld pulls in the full ~1.5 GB llvm).  The payload
is small enough to encode directly from the ARM ARM instruction forms, and the
result is verified with llvm-objdump.

Program (semihosting only — no Milbeaut peripheral needed):
    mov  x0, #SYS_WRITE0
    adr  x1, msg
    hlt  #0xf000
    mov  x0, #SYS_EXIT
    adr  x1, exit_block        ; A64 SYS_EXIT takes a *pointer* to {reason,subcode}
    hlt  #0xf000
park:
    wfe
    b    park
msg:      "S5M2 MACHINE BOOT OK\r\n" NUL
exit_block: .quad 0x20026, 0       ; ADP_Stopped_ApplicationExit, status 0
"""
import struct
import sys

BASE = 0x403880000          # kernel load address from the camera's Image header
MSG = b"S5M2 MACHINE BOOT OK\r\n\x00"


# ---- encoders ------------------------------------------------------------
def movz_x(rd, imm16):
    assert 0 <= imm16 < 65536
    return 0xD2800000 | (imm16 << 5) | rd


def hlt(imm16):
    return 0xD4400000 | (imm16 << 5)


def wfe():
    return 0xD503205F


def b_imm(byte_off):
    assert byte_off % 4 == 0
    return 0x14000000 | ((byte_off >> 2) & 0x3FFFFFF)


def adr(rd, byte_off):
    imm = byte_off
    assert -(1 << 20) <= imm < (1 << 20), imm
    immlo = imm & 3
    immhi = (imm >> 2) & 0x7FFFF
    return (0x10000000 | (immlo << 29) | (immhi << 5) | rd) & 0xFFFFFFFF


# ---- two-pass build ------------------------------------------------------
def build():
    """Emit code, then append data; ADR offsets are resolved once lengths
    are known.  The instruction count is fixed, so two passes suffice."""
    # pass 1: emit with placeholder ADR targets to learn the code length
    n = 9
    code_len = n * 4
    msg_off = code_len
    exit_off = (msg_off + len(MSG) + 7) & ~7     # 8-byte aligned

    ins = [
        movz_x(0, 0x04),                    # 0: SYS_WRITE0
        adr(1, msg_off - 1 * 4),            # 1: x1 = &msg
        hlt(0xF000),                        # 2
        movz_x(0, 0x18),                    # 3: SYS_EXIT
        adr(1, exit_off - 4 * 4),           # 4: x1 = &exit_block
        hlt(0xF000),                        # 5
        wfe(),                              # 6: park
        b_imm(-4),                          # 7
        wfe(),                              # 8: padding to keep n=9
    ]
    assert len(ins) == n

    pad = exit_off - (msg_off + len(MSG))
    data = MSG + b"\x00" * pad + struct.pack("<QQ", 0x20026, 0)
    blob = b"".join(struct.pack("<I", w) for w in ins) + data
    return blob, ins, msg_off, exit_off


if __name__ == "__main__":
    blob, ins, msg_off, exit_off = build()
    out = sys.argv[1] if len(sys.argv) > 1 else "boot_test.bin"
    with open(out, "wb") as f:
        f.write(blob)
    print(f"wrote {out}: {len(blob)} bytes, load address 0x{BASE:X}")
    print(f"  msg @ +0x{msg_off:X}, exit_block @ +0x{exit_off:X}")
    for i, w in enumerate(ins):
        print(f"  {i}: 0x{w:08X}")
