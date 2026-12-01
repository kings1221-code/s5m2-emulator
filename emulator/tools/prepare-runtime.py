#!/usr/bin/env python3
"""Prepare and verify the stock V3.7 runtime from the files in this checkout."""

import argparse
import fcntl
import hashlib
from pathlib import Path
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
UPDATE = ROOT / "firmware/S5m2_V37.bin"
COMPONENT = ROOT / "work/dec/all/06_compress_pr.bin"
NAND = ROOT / "work/nand/v37-rebuilt.raw"
UPDATE_HASH = "99180a1738d74d0d0062e146dd0f239f65cb5bca6b49a8d2a1a94a8018d93ffa"
COMPONENT_HASH = "7ffe8dfc4e610aa0347e56e080c65f2c309b76a03013a7b6f153e7cf025311b2"
NAND_HASH = "dc93008898cd24b47382780ed197037c0e5b36ac754a4b2d371cf8a71a5a245a"


def verify(path, expected):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {path} (expected {expected}, got {digest.hexdigest()})")


def assemble():
    if not UPDATE.exists():
        print("Assembling the original V3.7 update from three Git-tracked parts.", flush=True)
        with tempfile.NamedTemporaryFile(dir=UPDATE.parent) as out:
            for index in range(3):
                part = UPDATE.with_name(f"{UPDATE.name}.part-{index:02d}")
                with part.open("rb") as src:
                    for block in iter(lambda: src.read(1024 * 1024), b""):
                        out.write(block)
            out.flush()
            verify(Path(out.name), UPDATE_HASH)
            os.link(out.name, UPDATE)
    else:
        verify(UPDATE, UPDATE_HASH)


def prepare():
    for line in (ROOT / "artifacts/ram/SHA256SUMS").read_text().splitlines():
        expected, name = line.split()
        verify(ROOT / "artifacts/ram" / name, expected)
    assemble()
    if not COMPONENT.exists() or not NAND.exists():
        # An existing NAND may be in use. Build a disposable second image when
        # only its companion RTOS file has to be regenerated.
        with tempfile.TemporaryDirectory(dir=NAND.parent) as temp:
            output = Path(temp) / "nand.raw"
            subprocess.run([sys.executable, Path(__file__).with_name("v37-nand.py"),
                            UPDATE, COMPONENT.parent, output], check=True)
            verify(output, NAND_HASH)
            if not NAND.exists():
                os.link(output, NAND)
    verify(COMPONENT, COMPONENT_HASH)
    verify(NAND, NAND_HASH)
    print(f"Verified stock guest images, {COMPONENT.relative_to(ROOT)} and {NAND.relative_to(ROOT)}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        NAND.parent.mkdir(parents=True, exist_ok=True)
        with (NAND.parent / ".prepare.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            prepare()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Runtime preparation failed: {exc}\n")
