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

from runtime_boot import extract_program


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
        extract_program((cache / "program.bin").read_bytes(), boot)
        boot.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("update", type=Path)
    parser.add_argument("output", type=Path, help="new runtime directory")
    args = parser.parse_args()
    try:
        prepare(args.update, args.output)
    except (OSError, ValueError, struct.error, zlib.error, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")
