#!/usr/bin/env python3
"""Expand the bundled QEMU source and pinned subprojects into a local work tree."""

import configparser
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
from shutil import copytree


def check_archives(vendor):
    for entry in (vendor / "SHA256SUMS").read_text().splitlines():
        expected, name = entry.split()
        digest = hashlib.sha256()
        with (vendor / name).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise ValueError(f"SHA-256 mismatch for {name}")


def unpack(destination):
    vendor = Path(__file__).resolve().parent
    check_archives(vendor)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".qemu-source-", dir=destination.parent) as scratch:
        staging = Path(scratch)
        subprocess.run(["tar", "-xf", vendor / "qemu-9.2.4.tar.gz", "-C", staging], check=True)
        source = staging / "qemu-9.2.4"
        projects = source / "subprojects"
        for name in ("berkeley-softfloat-3", "berkeley-testfloat-3", "keycodemapdb"):
            subprocess.run(["tar", "-xf", vendor / (name + ".tar.gz"), "-C", projects], check=True)
            wrap = configparser.ConfigParser()
            wrap.read(projects / (name + ".wrap"))
            patch = wrap["wrap-git"].get("patch_directory")
            if patch:
                copytree(projects / "packagefiles" / patch, projects / name, dirs_exist_ok=True)
        source.rename(destination)


if __name__ == "__main__":
    unpack(Path(sys.argv[1]).resolve())
