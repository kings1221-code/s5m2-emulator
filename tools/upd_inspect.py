#!/usr/bin/env python3
"""LUMIX UPD 容器只读检查器 —— 解析明文元数据层，不动加密载荷。

用途：
  1) 读头部（机型 ID / 镜像大小 / CRC32 / 签名位置）
  2) 探测分区表，列出 分区名 / flags / 大小 / 地址
  3) 把 flags=2（明文）分区的数据导出来做字符串扫描
  4) 双机型对比：分区名集合差异（找"某机型多出来的分区"）

严格只读：只读本地文件，不连相机、不发任何设备命令。

用法：
    python3 tools/upd_inspect.py firmware/S5m2_V37.bin
    python3 tools/upd_inspect.py a.bin b.bin --diff
    python3 tools/upd_inspect.py a.bin --grep boot,sd,load,auto,exec,test
"""
import argparse
import hashlib
import json
import os
import re
import struct
import sys

ENTRY = 92
KNOWN_TABLE_OFFSETS = (0x2DC, 0x2EC, 0x2CC, 0x2FC)


def read_header(buf):
    h = {}
    h["magic"] = buf[0:4].hex() if len(buf) >= 4 else ""
    h["magic_ascii"] = buf[0:4].decode("latin-1")
    if len(buf) >= 8:
        h["block_size"] = struct.unpack_from("<I", buf, 4)[0]
    if len(buf) >= 0x1C:
        raw = buf[0x0C:0x1C]
        h["model_id_raw"] = raw.hex()
        h["model_id"] = raw.split(b"\x00")[0].decode("latin-1", "replace")
    if len(buf) >= 0x40:
        h["image_data_size"] = struct.unpack_from("<I", buf, 0x3C)[0]
    if len(buf) >= 0x44:
        h["crc32_field"] = hex(struct.unpack_from("<I", buf, 0x40)[0])
    if len(buf) >= 0x2A0:
        h["has_signature_region"] = buf[0x220:0x260].hex()[:32] + "..."
    h["file_size"] = len(buf)
    return h


def looks_like_table(buf, off, max_entries=400):
    """分区表启发式（离线校正版，2026-11-17）：

    实测 S5M2 V3.7 的真实布局为 —— 表偏移 = count 字段偏移 + 4：
        0x2E8  count(u32) = 58
        0x2EC  第 1 条记录（name[12] | addrA | size | addrB | flags | sha256[32] | nonce[32]）
    注意：flags=2 的占位记录 size 可以为 0（如名为 "boot" 的那条），
    旧版本用 size==0 作终止条件会把整张表判死，这是 bug。
    """
    if off + ENTRY > len(buf):
        return None
    entries = []
    for i in range(max_entries):
        p = off + i * ENTRY
        if p + ENTRY > len(buf):
            break
        name_raw = buf[p:p + 12]
        name = name_raw.split(b"\x00")[0]
        if not name or len(name) < 2:
            break
        if not all(32 <= c < 127 or c in (0x5F, 0x2D, 0x2E) for c in name):
            break
        addr_a, size, addr_b, flags = struct.unpack_from("<IIII", buf, p + 12)
        if flags > 8:                       # 真实 flags 只见过 2 / 3
            break
        if size > len(buf) * 2:
            break
        if addr_a > len(buf) * 2:
            break
        sha = buf[p + 28:p + 60]
        nonce = buf[p + 60:p + 92]
        entries.append({
            "name": name.decode("ascii", "replace"),
            "addr_a": hex(addr_a), "addr_b": hex(addr_b),
            "size": size, "flags": flags,
            "sha256": sha.hex(), "nonce": nonce.hex(),
        })
    return entries if len(entries) >= 8 else None


def find_tables(buf):
    """先按 count 字段定位（count 有效 → 记录紧随其后），失败再退回固定偏移扫描。"""
    out = []
    seen = set()
    for off in range(0x100, min(len(buf), 0x1000)):
        count = struct.unpack_from("<I", buf, off)[0] if off + 4 <= len(buf) else 0
        if not (8 <= count <= 300):
            continue
        e = looks_like_table(buf, off + 4)
        if e and len(e) >= min(8, count):
            key = (off, len(e))
            if key in seen:
                continue
            seen.add(key)
            out.append((off + 4, e, count))
            break          # 取第一个自洽的即可，后面的多是同表的错位视图
    if not out:
        for off in KNOWN_TABLE_OFFSETS:
            e = looks_like_table(buf, off)
            if e:
                out.append((off, e, len(e)))
    return out


PRINTABLE = re.compile(rb"[\x20-\x7e]{5,}")


def strings_of(blob, minlen=5):
    return [m.group().decode("latin-1") for m in re.finditer(rb"[\x20-\x7e]{%d,}" % minlen, blob)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--diff", action="store_true")
    ap.add_argument("--grep", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--dump-plain", action="store_true", help="导出 flags=2 的明文分区数据")
    args = ap.parse_args()

    report = {}
    for path in args.files:
        if not os.path.exists(path):
            print("缺失:", path); continue
        buf = open(path, "rb").read()
        info = {"header": read_header(buf), "tables": []}
        print("=" * 70)
        print(path, f"({len(buf):,} 字节)")
        for k, v in info["header"].items():
            print(f"  {k:22} {v}")
        tables = find_tables(buf)
        if not tables:
            print("  !! 没找到分区表（可能不是 UPD 容器，或布局未知）")
        for off, entries, count_hint in tables:
            print(f"  -- 分区表 @0x{off:X}：{len(entries)} 项（count 字段={count_hint}）")
            prot = sum(1 for e in entries if e["flags"] == 3)
            plain = sum(1 for e in entries if e["flags"] == 2)
            other = len(entries) - prot - plain
            print(f"     flags: 3(受保护)={prot}  2(明文/填充)={plain}  其他={other}")
            print(f"     {'name':14} {'flags':>5} {'size':>12} {'addr_a':>14}")
            for e in entries:
                print(f"     {e['name']:14} {e['flags']:>5} {e['size']:>12,} {e['addr_a']:>14}")
            info["tables"].append({"offset": hex(off), "entries": entries})

            if args.grep:
                kws = [k.strip().lower() for k in args.grep.split(",") if k.strip()]
                print(f"     -- 明文关键词扫描（{'/'.join(kws)}）")
                hits = 0
                for e in entries:
                    if e["flags"] != 2:
                        continue
                    blob = None
                    for candidate_off in (int(e["addr_a"], 16), int(e["addr_b"], 16)):
                        if 0 <= candidate_off < len(buf) and candidate_off + e["size"] <= len(buf):
                            blob = buf[candidate_off:candidate_off + e["size"]]
                            break
                    if blob is None:
                        continue
                    for s in strings_of(blob):
                        low = s.lower()
                        if any(k in low for k in kws):
                            hits += 1
                            if hits <= 120:
                                print(f"        [{e['name']}] {s[:110]}")
                print(f"        命中 {hits} 条")
        report[path] = info

    if args.diff and len(args.files) >= 2:
        print("=" * 70)
        print("分区名集合差异")
        sets = {}
        for p, info in report.items():
            names = set()
            for t in info["tables"]:
                for e in t["entries"]:
                    names.add(e["name"])
            sets[p] = names
        keys = list(sets)
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                a, b = keys[i], keys[j]
                print(f"\n  {os.path.basename(a)} 独有: {sorted(sets[a] - sets[b])}")
                print(f"  {os.path.basename(b)} 独有: {sorted(sets[b] - sets[a])}")
                print(f"  共有 {len(sets[a] & sets[b])} 项")

    if args.out:
        with open(args.out, "w") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        print("\n报告已写入", args.out)


if __name__ == "__main__":
    main()
