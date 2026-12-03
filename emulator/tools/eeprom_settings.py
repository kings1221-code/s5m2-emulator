"""Store the overwrite EEPROM and restore it to the virtual NAND's A/B banks."""

from contextlib import contextmanager
import fcntl
from hashlib import sha256
from mmap import mmap
import os
from pathlib import Path
from runpy import run_path
from shutil import copyfile
import tempfile


NAND = run_path(str(Path(__file__).with_name("prepare-nand-boot.py")))
PAGE_SIZE = NAND["PAGE_SIZE"]
RAW_PAGE_SIZE = NAND["RAW_PAGE_SIZE"]
EEPROM_SIZE = NAND["BLOCK_SIZE"]
NAND_SIZE = NAND["BLOCK_COUNT"] * NAND["RAW_BLOCK_SIZE"]
# V3.6 and V3.7 place eep_ow_a/b at logical NAND offsets 0x6220000/0x6240000.
EEPROM_BANKS = (0x6220000 // EEPROM_SIZE, 0x6240000 // EEPROM_SIZE)
MAGIC = b"S5M2EEP1"


def firmware_digest(path):
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


@contextmanager
def profile_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(f"设置文件正被另一个模拟器使用：{path}") from None
        yield


def load_profile(path, digest):
    if not path.exists():
        return None
    data = path.read_bytes()
    header = MAGIC + digest
    if not data.startswith(header):
        raise ValueError(f"设置文件的格式或固件指纹不匹配：{path}")
    checksum = data[len(header):len(header) + 32]
    eeprom = data[len(header) + 32:]
    if len(eeprom) != EEPROM_SIZE or sha256(eeprom).digest() != checksum:
        raise ValueError(f"设置文件校验失败：{path}")
    return eeprom


def save_profile(path, digest, eeprom):
    if len(eeprom) != EEPROM_SIZE or not any(eeprom):
        raise ValueError("模拟器未导出有效的 EEPROM 设置区")
    with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
        pending = Path(scratch) / "profile"
        with pending.open("wb") as out:
            out.write(MAGIC + digest + sha256(eeprom).digest() + eeprom)
            out.flush()
            os.fsync(out.fileno())
        pending.replace(path)


def restore_nand(source, destination, eeprom):
    copyfile(source, destination)
    with destination.open("r+b") as image, mmap(image.fileno(), 0) as raw:
        blocks = NAND["logical_blocks"](raw)
        if not all(bank in blocks for bank in EEPROM_BANKS):
            raise ValueError(f"NAND 缺少 EEPROM 设置区：{source}")
        for bank in EEPROM_BANKS:
            start = blocks[bank]
            for page in range(EEPROM_SIZE // PAGE_SIZE):
                data_start = page * PAGE_SIZE
                physical_start = start + page * RAW_PAGE_SIZE
                raw[physical_start:physical_start + PAGE_SIZE] = (
                    eeprom[data_start:data_start + PAGE_SIZE])
