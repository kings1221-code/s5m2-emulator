#!/usr/bin/env python3
"""Prepare a camera-ui boot directory from an original DC-S5M2 V3.6 package."""

import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib


def prepare(update, output):
    with update.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != "694fbee04df198fe3ce2df810b9f81ce75140d5c0fbe55ec11a1d4c126450afc":
        raise ValueError("expected the original DC-S5M2 V3.6 package")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(f"expected a new output directory: {output}")

    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        cache = Path(temp) / "plain"
        boot = Path(temp) / "boot"
        boot.mkdir()
        subprocess.run([sys.executable, Path(__file__).with_name("v37-nand.py"),
                        update, boot, boot / "nand.raw"], check=True,
                       env={**os.environ, "S5M2_PLAIN_CACHE": str(cache.resolve())})
        program = (cache / "program.bin").read_bytes()
        # The program's storage table uses 512-byte sectors. Linux is gzip;
        # DTB totalsize and squashfs bytes_used exclude the sector padding.
        for index, name in [(0, "rtos.bin"), (3, "kernel.bin"), (4, "camera.dtb"),
                            (5, "rfs1.image"), (6, "rfs2.image")]:
            sector, count = struct.unpack_from("<II", program, index * 32 + 16)
            data = program[sector * 512:(sector + count) * 512]
            if index == 3:
                data = zlib.decompress(data, wbits=31)
            elif index == 4:
                data = data[:struct.unpack_from(">I", data, 4)[0]]
            elif index in (5, 6):
                data = data[:struct.unpack_from("<Q", data, 40)[0]]
            (boot / name).write_bytes(data)
        dtb = boot / "camera.dtb"
        subprocess.run(["fdtput", "-r", dtb, "/cpus/cpu@0", "/cpus/cpu@1", "/cpus/cpu@2"],
                       check=True)
        for node in ("/shared_commem", "/soc/snrtos0@6", "/soc/snrtos0@7"):
            subprocess.run(["fdtput", "-t", "s", dtb, node, "status", "okay"], check=True)
        boot.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("update", type=Path)
    parser.add_argument("output", type=Path, help="new runtime directory")
    args = parser.parse_args()
    try:
        prepare(args.update, args.output)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")
