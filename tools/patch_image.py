#!/usr/bin/env python3
"""Inject binary patches into a firmware image, for the QEMU platform.

Two patch forms:

    --patch OFFSET=HEX      write the hex bytes at that file offset
    --string OLD=NEW        replace an ASCII run in place (same length only)

`--string` is the one that's useful for experiments: you change a value the
kernel prints, boot it, and read the new value off the console. That is the
whole point of the emulator — observe the effect of a change without touching
the camera.

Examples:

    # make the kernel report a different version (same length)
    tools/patch_image.py artifacts/ram/kernel_13.8mb.bin /tmp/k.bin \\
        --string 4.19.124=4.19.999

    # then
    ./emulator/run.sh --full --kernel /tmp/k.bin --timeout 25

Every patch prints the byte offset it landed on, so the change is auditable.
"""
import argparse
import sys


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--patch", action="append", default=[],
                    metavar="OFFSET=HEX")
    ap.add_argument("--string", action="append", default=[],
                    metavar="OLD=NEW")
    a = ap.parse_args()

    if not a.patch and not a.string:
        raise SystemExit("nothing to do: give --patch and/or --string")

    buf = bytearray(open(a.input, "rb").read())
    print(f"input  {a.input}: {len(buf):,} bytes")

    for spec in a.patch:
        if "=" not in spec:
            raise SystemExit(f"bad --patch {spec!r}")
        off_s, hex_s = spec.split("=", 1)
        off = int(off_s, 0)
        data = bytes.fromhex(hex_s.replace(" ", ""))
        old = bytes(buf[off:off + len(data)])
        buf[off:off + len(data)] = data
        print(f"  patch  0x{off:X}: {old.hex(' ')} -> {data.hex(' ')}")

    for spec in a.string:
        if "=" not in spec:
            raise SystemExit(f"bad --string {spec!r}")
        old_s, new_s = spec.split("=", 1)
        old, new = old_s.encode(), new_s.encode()
        if len(old) != len(new):
            raise SystemExit(f"--string {spec!r}: lengths differ "
                             f"({len(old)} vs {len(new)}); pad it yourself")
        hits = []
        p = 0
        while True:
            i = bytes(buf).find(old, p)
            if i < 0:
                break
            hits.append(i)
            p = i + 1
        if not hits:
            raise SystemExit(f"--string {spec!r}: {old_s!r} not found")
        for i in hits:
            buf[i:i + len(new)] = new
        print(f"  string {old_s!r} -> {new_s!r}: {len(hits)} hit(s) at "
              f"{['0x%X' % h for h in hits[:6]]}")

    open(a.output, "wb").write(bytes(buf))
    print(f"output {a.output}: {len(buf):,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
