#!/usr/bin/env python3
"""Prepare an emulator-friendly device tree from the camera's own DTB.

The production DTB is deliberately hostile to observation:

    bootargs = "... loglevel=0 console=null"
    status   = "disabled"          on the console UART

so nothing is ever printed.  For emulator work we keep every address and
property identical, and change only what is needed to see the kernel boot:

  * /chosen/bootargs          console=null -> console=ttyUSI0,115200n8
                              loglevel=0   -> loglevel=8
                              (+ earlycon=mlb_usio,mmio,0xe700070)
  * /soc/usio_uart@e700070    status       "disabled" -> "okay"

Everything else is left byte-identical in meaning.  Using dtc for the
round-trip means we do not need to reimplement FDT editing.

Usage:
    prepare_dtb.py <input.dtb> <output.dtb> [--root=...] [--append=...]
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CONSOLE_MMIO = 0x0E700070
CONSOLE_NODE = "usio_uart@e700070"


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        sys.stderr.write(r.stdout)
        sys.stderr.write(r.stderr)
        raise SystemExit(f"command failed: {' '.join(map(str, cmd))}")
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--single-cpu", action="store_true",
                    help="删掉 cpu@1..3，让 Linux 只用一个核（核 1-3 留给 RTOS）")
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--root", default=None,
                    help="override root= in bootargs (e.g. /dev/ram0)")
    ap.add_argument("--append", default="",
                    help="extra bootargs appended verbatim")
    ap.add_argument("--console", default="ttyUSI0,115200n8")
    ap.add_argument("--keep-bootargs", action="store_true",
                    help="do not rewrite bootargs at all")
    args = ap.parse_args()

    dtc = shutil.which("dtc")
    if not dtc:
        raise SystemExit("dtc not found (brew install dtc)")

    with tempfile.TemporaryDirectory() as td:
        dts = Path(td) / "in.dts"
        out_dts = Path(td) / "out.dts"
        run([dtc, "-I", "dtb", "-O", "dts", "-o", str(dts), args.input])
        text = dts.read_text()

        if not args.keep_bootargs:
            m = re.search(r'(bootargs\s*=\s*")([^"]*)(")', text)
            if not m:
                raise SystemExit("bootargs not found in /chosen")
            ba = m.group(2)

            if args.root:
                ba = re.sub(r"root=\S+", f"root={args.root}", ba)

            # console=null must go, otherwise the kernel stays silent
            if "console=" in ba:
                ba = re.sub(r"console=\S+", f"console={args.console}", ba)
            else:
                ba += f" console={args.console}"

            if "loglevel=" in ba:
                ba = re.sub(r"loglevel=\d+", "loglevel=8", ba)
            else:
                ba += " loglevel=8"

            if "earlycon" not in ba:
                ba += (f" earlycon=mlb_usio,mmio,0x{CONSOLE_MMIO:x}")

            if args.append:
                ba += " " + args.append

            text = text[:m.start(2)] + ba + text[m.end(2):]

        if args.single_cpu:
            # Linux 只留 cpu@0。真实固件里 cpu@1..3 是给 RTOS 的（DTB 原本把
            # cpu@0..2 标成 disabeld/disabled、只留 cpu@3 okay），但 4.19 的
            # PSCI SMP 路径不查 status，仍会把它们拉起来覆盖 RTOS。
            # 直接删掉节点最干净：Linux 只剩一个核。
            for n in ("1", "2", "3"):
                pat = re.compile(r"\n\t\tcpu@%s \{\n(?:.*?\n)*?\t\t\};" % n)
                text, cnt = pat.subn("", text)
                if cnt != 1:
                    raise SystemExit(f"cpu@{n}: expected 1 match, got {cnt}")

        # enable the console UART node only
        node_re = re.compile(
            r"(\b" + re.escape(CONSOLE_NODE) + r"\s*\{)(.*?)(\n(\t*)\};)",
            re.S)
        nm = node_re.search(text)
        if not nm:
            raise SystemExit(f"node {CONSOLE_NODE} not found")
        body = nm.group(2)
        if "status" in body:
            body = re.sub(r'status\s*=\s*"[^"]*"', 'status = "okay"', body)
        else:
            body += '\n\t\t\tstatus = "okay";'
        text = text[:nm.start(2)] + body + text[nm.end(2):]

        out_dts.write_text(text)
        run([dtc, "-I", "dts", "-O", "dtb", "-o", args.output, str(out_dts)])

    print(f"wrote {args.output}")
    # echo the result for review
    with tempfile.TemporaryDirectory() as td:
        back = Path(td) / "back.dts"
        run([dtc, "-I", "dtb", "-O", "dts", "-o", str(back), args.output])
        t = back.read_text()
        print("\n/chosen:")
        for line in re.search(r"chosen \{(.*?)\n\t\};", t, re.S).group(1).splitlines():
            print("   ", line.strip())
        print(f"\n{CONSOLE_NODE}:")
        m = re.search(re.escape(CONSOLE_NODE) + r"\s*\{(.*?)\n\t\t\};", t, re.S)
        for line in m.group(1).splitlines():
            print("   ", line.strip())


if __name__ == "__main__":
    main()
