#!/usr/bin/env python3
"""Unpack the verified V3.7 RTOS component or pack a modified RTOS image."""

import argparse
import ctypes
from ctypes.util import find_library
from hashlib import sha256
from pathlib import Path
import shutil
import struct
import subprocess


BLOCK_OFFSET = 0x800
LEGACY_BLOCK_OFFSET = 0xA00
BLOCK_SIZE = 0xE176AD
MAX_BLOCK_SIZE = 0x1000000
IMAGE_SIZE = 0x225C580
BLOCK_SHA256 = "674d5c8fe928b413655d4014e9f62bd4fdaa32c8dc6746c7ffa5c6c1b2a2c622"


def find_lz4():
    """Locate liblz4, falling back to the usual Homebrew/system paths."""
    found = find_library("lz4")
    if found:
        return found
    candidates = [
        "/opt/homebrew/lib/liblz4.dylib",
        "/opt/homebrew/lib/liblz4.1.dylib",
        "/usr/local/lib/liblz4.dylib",
        "/usr/lib/liblz4.so.1",
        "/usr/lib/x86_64-linux-gnu/liblz4.so.1",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    brew = shutil.which("brew")
    if brew:
        try:
            prefix = subprocess.run([brew, "--prefix", "lz4"], check=True,
                                    capture_output=True, text=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None
        for name in ("liblz4.dylib", "liblz4.1.dylib"):
            path = Path(prefix) / "lib" / name
            if path.exists():
                return str(path)
    return None


def decompress(library, block):
    output = ctypes.create_string_buffer(IMAGE_SIZE)
    length = library.LZ4_decompress_safe(block, output, len(block), IMAGE_SIZE)
    if length != IMAGE_SIZE:
        raise ValueError(f"expected {IMAGE_SIZE} unpacked bytes, got {length}")
    return output.raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("unpack", "pack"))
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--library", default=None,
                        help="path to the shared liblz4 library")
    args = parser.parse_args()
    if not args.library:
        args.library = find_lz4()
    if not args.library:
        parser.error("liblz4 not found. Provide its path with --library")
    if args.input.resolve() == args.output.resolve():
        parser.error("input and output must be different files")

    try:
        library = ctypes.CDLL(args.library)
        signature = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        library.LZ4_decompress_safe.argtypes = signature
        library.LZ4_compress_HC.argtypes = [*signature, ctypes.c_int]
        if args.operation == "unpack":
            with args.input.open("rb") as source:
                header = source.read(8)
                offset = (BLOCK_OFFSET if header == struct.pack("<II", IMAGE_SIZE, BLOCK_SIZE)
                          else LEGACY_BLOCK_OFFSET)
                source.seek(offset)
                block = source.read(BLOCK_SIZE)
            if sha256(block).hexdigest() != BLOCK_SHA256:
                raise ValueError("input does not contain the original V3.7 LZ4 block")
            output = decompress(library, block)
        else:
            if args.input.stat().st_size != IMAGE_SIZE:
                raise ValueError(f"RTOS image must contain exactly {IMAGE_SIZE} bytes")
            image = args.input.read_bytes()
            buffer = ctypes.create_string_buffer(MAX_BLOCK_SIZE)
            length = library.LZ4_compress_HC(image, buffer, len(image), len(buffer), 9)
            if length <= 0:
                raise ValueError("compressed block exceeds the 16 MiB emulator window")
            output = buffer[:length]
            if decompress(library, output) != image:
                raise ValueError("verification after compression failed")
        args.output.write_bytes(output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    print(f"{args.output}: {len(output)} bytes, SHA-256 {sha256(output).hexdigest()}")


if __name__ == "__main__":
    main()
