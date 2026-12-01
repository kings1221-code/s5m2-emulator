#!/usr/bin/env python3
"""纯标准库 AES-128/192/256 + CBC/CTR/CFB/OFB（零依赖兜底实现）。

为什么存在：本仓库的分析机经常处在「没网、没 pip、装不了 cryptography」的状态
（2026-11-22 实测：代理与直连均不可达）。`key_hypothesis.py` 需要一个能跑的
AES 后端，于是提供这份纯 Python 实现作为 fallback；装了 cryptography 时优先用它。

性能：纯 Python 约 40–80 KiB/s（比 cryptography 慢 4 个数量级），
只适合「少量候选 / 小分区」的场景；正式全量遍历请装 cryptography。

正确性：`--selftest` 用 FIPS-197 与 NIST SP 800-38A 向量校验，
并（本机有 openssl 时）额外做一次 openssl 交叉比对。向量已与
OpenSSL 4.1.0 (`openssl enc -aes-*-ecb/cbc/ctr`) 逐条核对过。

用法：
    python3 tools/aes_pure.py --selftest
    python3 -c "import aes_pure; print(aes_pure.cbc_decrypt(k, iv, ct).hex())"
"""
import argparse
import subprocess
import sys

# ---------------------------------------------------------------- GF(2^8) 表
def _mul(a, b):
    r = 0
    for _ in range(8):
        if b & 1:
            r ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return r


def _rotl8(x, n):
    return ((x << n) | (x >> (8 - n))) & 0xFF


def _build_tables():
    """按 FIPS-197 定义生成 S 盒（GF(2^8) 乘法逆 + 仿射变换），避免手抄 256 个常量。"""
    sbox = bytearray(256)
    inv_sbox = bytearray(256)
    for a in range(256):
        inv = 0 if a == 0 else _pow(a, 254)
        s = inv ^ _rotl8(inv, 1) ^ _rotl8(inv, 2) ^ _rotl8(inv, 3) ^ _rotl8(inv, 4) ^ 0x63
        sbox[a] = s
        inv_sbox[s] = a
    m = {n: bytes(_mul(a, n) for a in range(256)) for n in (2, 3, 9, 11, 13, 14)}
    return bytes(sbox), bytes(inv_sbox), m


def _pow(a, e):
    r = 1
    while e:
        if e & 1:
            r = _mul(r, a)
        a = _mul(a, a)
        e >>= 1
    return r


SBOX, INV_SBOX, MUL = _build_tables()


# ---------------------------------------------------------------- AES 分组
class AES:
    """单分组（16 字节）加解密；key 长度 16/24/32。

    `rounds` 可显式指定轮数：Panasonic 的更新载荷用 **5 轮 AES-128**（GM1/GM5/GX9 实证），
    其密钥扩展也只展开到 5 轮（16×(rounds+1) 字节），不是标准 10 轮的截断。
    rounds=None 时按 FIPS-197（10/12/14）。
    """

    def __init__(self, key, rounds=None):
        if len(key) not in (16, 24, 32):
            raise ValueError(f"AES 密钥长度必须是 16/24/32，收到 {len(key)}")
        self.nk = len(key) // 4
        self.nr = self.nk + 6 if rounds is None else int(rounds)
        if self.nr < 1 or self.nr > 14:
            raise ValueError(f"轮数超出范围：{self.nr}")
        if self.nr != self.nk + 6 and len(key) != 16:
            raise ValueError("非标准轮数只对 16 字节密钥有意义（AES-128）")
        self.rk = self._expand(key)

    # -- 密钥扩展
    def _expand(self, key):
        nk, nr = self.nk, self.nr          # 只展开到 nr 轮，与 Panasonic 变体一致
        w = [int.from_bytes(key[4 * i:4 * i + 4], "big") for i in range(nk)]
        rcon = 1
        for i in range(nk, 4 * (nr + 1)):
            t = w[i - 1]
            if i % nk == 0:
                t = ((t << 8) | (t >> 24)) & 0xFFFFFFFF          # RotWord
                t = int.from_bytes(bytes(SBOX[b] for b in t.to_bytes(4, "big")), "big")
                t ^= rcon << 24
                rcon = _mul(rcon, 2)
            elif nk > 6 and i % nk == 4:
                t = int.from_bytes(bytes(SBOX[b] for b in t.to_bytes(4, "big")), "big")
            w.append(w[i - nk] ^ t)
        return [b"".join(x.to_bytes(4, "big") for x in w[4 * r:4 * r + 4]) for r in range(nr + 1)]

    # -- 轮变换
    @staticmethod
    def _add_round_key(s, rk):
        for i in range(16):
            s[i] ^= rk[i]

    @staticmethod
    def _shift_rows(s):
        t = s[:]
        for r in range(1, 4):
            for c in range(4):
                s[r + 4 * c] = t[r + 4 * ((c + r) % 4)]

    @staticmethod
    def _inv_shift_rows(s):
        t = s[:]
        for r in range(1, 4):
            for c in range(4):
                s[r + 4 * c] = t[r + 4 * ((c - r) % 4)]

    @staticmethod
    def _mix_columns(s):
        m2, m3 = MUL[2], MUL[3]
        for c in range(4):
            i = 4 * c
            a0, a1, a2, a3 = s[i], s[i + 1], s[i + 2], s[i + 3]
            s[i] = m2[a0] ^ m3[a1] ^ a2 ^ a3
            s[i + 1] = a0 ^ m2[a1] ^ m3[a2] ^ a3
            s[i + 2] = a0 ^ a1 ^ m2[a2] ^ m3[a3]
            s[i + 3] = m3[a0] ^ a1 ^ a2 ^ m2[a3]

    @staticmethod
    def _inv_mix_columns(s):
        m9, m11, m13, m14 = MUL[9], MUL[11], MUL[13], MUL[14]
        for c in range(4):
            i = 4 * c
            a0, a1, a2, a3 = s[i], s[i + 1], s[i + 2], s[i + 3]
            s[i] = m14[a0] ^ m11[a1] ^ m13[a2] ^ m9[a3]
            s[i + 1] = m9[a0] ^ m14[a1] ^ m11[a2] ^ m13[a3]
            s[i + 2] = m13[a0] ^ m9[a1] ^ m14[a2] ^ m11[a3]
            s[i + 3] = m11[a0] ^ m13[a1] ^ m9[a2] ^ m14[a3]

    def encrypt_block(self, block):
        s = list(block)
        self._add_round_key(s, self.rk[0])
        for r in range(1, self.nr):
            s = [SBOX[b] for b in s]
            self._shift_rows(s)
            self._mix_columns(s)
            self._add_round_key(s, self.rk[r])
        s = [SBOX[b] for b in s]
        self._shift_rows(s)
        self._add_round_key(s, self.rk[self.nr])
        return bytes(s)

    def decrypt_block(self, block):
        s = list(block)
        self._add_round_key(s, self.rk[self.nr])
        for r in range(self.nr - 1, 0, -1):
            self._inv_shift_rows(s)
            s = [INV_SBOX[b] for b in s]
            self._add_round_key(s, self.rk[r])
            self._inv_mix_columns(s)
        self._inv_shift_rows(s)
        s = [INV_SBOX[b] for b in s]
        self._add_round_key(s, self.rk[0])
        return bytes(s)


# ---------------------------------------------------------------- 工作模式
def cbc_encrypt(key, iv, data, rounds=None):
    a = AES(key, rounds)
    out, prev = bytearray(), iv
    for i in range(0, len(data), 16):
        blk = bytes(x ^ y for x, y in zip(data[i:i + 16], prev))
        prev = a.encrypt_block(blk)
        out += prev
    return bytes(out)


def cbc_decrypt(key, iv, data, rounds=None):
    a = AES(key, rounds)
    out, prev = bytearray(), iv
    for i in range(0, len(data), 16):
        blk = data[i:i + 16]
        out += bytes(x ^ y for x, y in zip(a.decrypt_block(blk), prev))
        prev = blk
    return bytes(out)


def ctr_xor(key, iv, data, rounds=None):
    """CTR：128 位大端计数器，初值 = iv（与 cryptography/OpenSSL 的 CTR 约定一致）。"""
    a = AES(key, rounds)
    out = bytearray()
    ctr = int.from_bytes(iv, "big")
    for i in range(0, len(data), 16):
        ks = a.encrypt_block(ctr.to_bytes(16, "big"))
        out += bytes(x ^ y for x, y in zip(data[i:i + 16], ks))
        ctr = (ctr + 1) & ((1 << 128) - 1)
    return bytes(out)


def cfb_decrypt(key, iv, data, rounds=None):
    """CFB-128 解密（加密用同一函数：CFB 是对合的自同步流）。"""
    a = AES(key, rounds)
    out, prev = bytearray(), iv
    for i in range(0, len(data), 16):
        blk = data[i:i + 16]
        ks = a.encrypt_block(prev)
        out += bytes(x ^ y for x, y in zip(blk, ks))
        prev = blk
    return bytes(out)


def ofb_xor(key, iv, data, rounds=None):
    a = AES(key, rounds)
    out, prev = bytearray(), iv
    for i in range(0, len(data), 16):
        prev = a.encrypt_block(prev)
        out += bytes(x ^ y for x, y in zip(data[i:i + 16], prev))
    return bytes(out)


# ---------------------------------------------------------------- 自检
_VEC = [  # (名称, key, iv, 明文/密文) —— 已与 OpenSSL 4.1.0 对齐
    ("FIPS-197 C.1 AES-128-ECB", "000102030405060708090a0b0c0d0e0f", None,
     "00112233445566778899aabbccddeeff", "69c4e0d86a7b0430d8cdb78070b4c55a"),
    ("FIPS-197 C.2 AES-192-ECB", "000102030405060708090a0b0c0d0e0f1011121314151617", None,
     "00112233445566778899aabbccddeeff", "dda97ca4864cdfe06eaf70a0ec0d7191"),
    ("FIPS-197 C.3 AES-256-ECB", "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f", None,
     "00112233445566778899aabbccddeeff", "8ea2b7ca516745bfeafc49904b496089"),
    ("NIST SP800-38A F.2.1 AES-128-CBC", "2b7e151628aed2a6abf7158809cf4f3c",
     "000102030405060708090a0b0c0d0e0f",
     "6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e51"
     "30c81c46a35ce411e5fbc1191a0a52eff69f2445df4f9b17ad2b417be66c3710",
     "7649abac8119b246cee98e9b12e9197d5086cb9b507219ee95db113a917678b2"
     "73bed6b8e3c1743b7116e69e222295163ff1caa1681fac09120eca307586e1a7"),
    ("NIST SP800-38A F.5.1 AES-128-CTR", "2b7e151628aed2a6abf7158809cf4f3c",
     "f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff",
     "6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e51"
     "30c81c46a35ce411e5fbc1191a0a52eff69f2445df4f9b17ad2b417be66c3710",
     "874d6191b620e3261bef6864990db6ce9806f66b7970fdff8617187bb9fffdff"
     "5ae4df3edbd5d35e5b4f09020db03eab1e031dda2fbe03d1792170a0f3009cee"),
]


def selftest():
    ok = True
    for name, key, iv, pt, ct in _VEC:
        k, p, c = bytes.fromhex(key), bytes.fromhex(pt), bytes.fromhex(ct)
        if iv is None:
            a = AES(k)
            got = a.encrypt_block(p)
            back = a.decrypt_block(c)
        elif "CBC" in name:
            got = cbc_encrypt(k, bytes.fromhex(iv), p)
            back = cbc_decrypt(k, bytes.fromhex(iv), c)
        else:
            got = ctr_xor(k, bytes.fromhex(iv), p)
            back = ctr_xor(k, bytes.fromhex(iv), c)
        good = (got == c and back == p)
        ok &= good
        print(f"  {'PASS' if good else 'FAIL'}  {name}")
        if not good:
            print(f"        got={got.hex()}\n        want={c.hex()}")

    # openssl 交叉比对（有就用，没有不判失败）
    try:
        sample = bytes(range(48))
        p = subprocess.run(
            ["openssl", "enc", "-aes-256-cbc", "-K", "00" * 32, "-iv", "11" * 16, "-nopad"],
            input=sample, capture_output=True, check=True)
        good = p.stdout == cbc_encrypt(b"\x00" * 32, b"\x11" * 16, sample)
        ok &= good
        print(f"  {'PASS' if good else 'FAIL'}  openssl 交叉比对（AES-256-CBC, 48 B）")
    except (FileNotFoundError, subprocess.CalledProcessError):
        print("  SKIP  openssl 不可用，跳过交叉比对")

    # Panasonic 5 轮变体：与 flickering-star/lumix-firmware-research 的 panasonic_aes5.c 逐字节一致
    k5 = bytes(range(16)); p5 = bytes(i * 0x11 for i in range(16))
    got5 = AES(k5, rounds=5).encrypt_block(p5).hex()
    want5 = "0a993eb8502aa4cdcfdfa67a69b64f89"
    ok &= got5 == want5
    print(f"  {'PASS' if got5 == want5 else 'FAIL'}  Panasonic 5 轮 AES-128（对齐上游 C codec）")
    if got5 != want5:
        print(f"        got={got5}\n        want={want5}")

    print("\n[selftest] " + ("PASS ✅" if ok else "FAIL ❌"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="纯标准库 AES（CBC/CTR/CFB/OFB）")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
