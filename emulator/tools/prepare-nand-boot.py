#!/usr/bin/env python3
"""Recover the direct-boot components from an S5M2 raw NAND image."""

import argparse
import fcntl
from mmap import ACCESS_READ, mmap
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

from runtime_boot import extract_program

PAGE_SIZE = 2048
RAW_PAGE_SIZE = PAGE_SIZE + 64
PAGES_PER_BLOCK = 64
BLOCK_COUNT = 2048
BLOCK_SIZE = PAGE_SIZE * PAGES_PER_BLOCK
RAW_BLOCK_SIZE = RAW_PAGE_SIZE * PAGES_PER_BLOCK
PROGRAM_SIZE = 0x2cc0000
RTOS_PAYLOAD_SIZE = 0x1000000


def logical_blocks(raw):
    blocks = {}
    for physical in range(BLOCK_COUNT):
        start = physical * RAW_BLOCK_SIZE
        first, second = (raw[pos + PAGE_SIZE:pos + RAW_PAGE_SIZE]
                         for pos in (start, start + RAW_PAGE_SIZE))
        # A rebuilt image has identical tags on both pages. The installer
        # places the tag on page zero and leaves page one's spare area erased.
        for spare in (first, second):
            if spare[:3] == b"\xff\xff\x00" and spare[5] != 0xff:
                logical = int.from_bytes(spare[3:5], "big")
                if logical in blocks:
                    raise ValueError(f"duplicate logical NAND block {logical:#x}")
                blocks[logical] = start
                break
    return blocks


def read_blocks(raw, blocks, start_block, size):
    data = bytearray()
    for logical in range(start_block, start_block + size // BLOCK_SIZE):
        if logical not in blocks:
            raise ValueError(f"missing logical NAND block {logical:#x}")
        block = blocks[logical]
        for page in range(block, block + RAW_BLOCK_SIZE, RAW_PAGE_SIZE):
            data += raw[page:page + PAGE_SIZE]
    return data


def prepare(nand, output):
    if output.exists():
        raise FileExistsError(f"expected a new output directory: {output}")
    with nand.open("rb") as source:
        fcntl.lockf(source, fcntl.LOCK_SH | fcntl.LOCK_NB)
        if source.seek(0, 2) != BLOCK_COUNT * RAW_BLOCK_SIZE:
            raise ValueError("expected 2048 raw NAND blocks with 64 2048+64 byte pages each")
        with mmap(source.fileno(), 0, access=ACCESS_READ) as raw:
            blocks = logical_blocks(raw)
            if 0 not in blocks:
                raise ValueError("missing NAND master boot record")
            mbr = blocks[0]
            sector, count = struct.unpack_from("<II", raw, mbr + 454)
            start, remainder = divmod(sector * 512, BLOCK_SIZE)
            if (raw[mbr + 510:mbr + 512] != b"\x55\xaa" or not start or remainder or
                    count * 512 < PROGRAM_SIZE + RTOS_PAYLOAD_SIZE):
                raise ValueError("invalid NAND boot partition")
            program = read_blocks(raw, blocks, start, PROGRAM_SIZE)
            payload = read_blocks(raw, blocks, start + PROGRAM_SIZE // BLOCK_SIZE,
                                  RTOS_PAYLOAD_SIZE)

    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        boot = Path(temp) / "boot"
        boot.mkdir()
        extract_program(program, boot)
        (boot / "06_compress_pr.bin").write_bytes(payload)
        boot.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nand", type=Path)
    parser.add_argument("output", type=Path, help="new runtime directory")
    args = parser.parse_args()
    try:
        prepare(args.nand, args.output)
    except (OSError, ValueError, struct.error, zlib.error, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")
