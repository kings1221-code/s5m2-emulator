"""Extract the direct-boot components from a stock S5M2 program partition."""

from pathlib import Path
import struct
import subprocess
import zlib


def extract_program(program, output: Path):
    # Entries 0 and 3–6 are RTOS, Linux, DTB and the two squashfs images.
    # The program table describes each component in 512-byte sectors.
    for index, name in [(0, "rtos.bin"), (3, "kernel.bin"), (4, "camera.dtb"),
                        (5, "rfs1.image"), (6, "rfs2.image")]:
        sector, count = struct.unpack_from("<II", program, index * 32 + 16)
        start, end = sector * 512, (sector + count) * 512
        if not sector or not count or end > len(program):
            raise ValueError(f"{name}: invalid program table extent")
        data = program[start:end]
        if index == 3:
            data = zlib.decompress(data, wbits=31)
        elif index == 4:
            magic, size = struct.unpack_from(">II", data)
            if magic != 0xd00dfeed or not 40 <= size <= len(data):
                raise ValueError("camera.dtb: invalid DTB header")
            data = data[:size]
        elif index in (5, 6):
            size, = struct.unpack_from("<Q", data, 40)
            if data[:4] != b"hsqs" or not 96 <= size <= len(data):
                raise ValueError(f"{name}: invalid squashfs header")
            data = data[:size]
        (output / name).write_bytes(data)

    dtb = output / "camera.dtb"
    subprocess.run(["fdtput", "-r", dtb, "/cpus/cpu@0", "/cpus/cpu@1", "/cpus/cpu@2"],
                   check=True)
    for node in ("/shared_commem", "/soc/snrtos0@6", "/soc/snrtos0@7"):
        subprocess.run(["fdtput", "-t", "s", dtb, node, "status", "okay"], check=True)
