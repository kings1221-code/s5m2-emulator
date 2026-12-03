"""Launch an S5M2 with a fresh virtual SD card and open its Chinese menu."""

import argparse
from contextlib import contextmanager
from functools import partial
import json
import os
from pathlib import Path
from runpy import run_path
from shutil import which
import signal
import socket
import subprocess
import sys
import tempfile
import time

from camera_menu import CameraMenu
from eeprom_settings import NAND_SIZE, firmware_digest, load_profile, profile_lock, restore_nand, save_profile
from runtime_boot import extract_program


TOOLS = Path(__file__).resolve().parent
EMULATOR = TOOLS.parent
ROOT = EMULATOR.parent
STOCK_NAND = ROOT / "work/nand/v37-rebuilt.raw"
STOCK_PAYLOAD = ROOT / "work/dec/all/06_compress_pr.bin"
DEFAULT_QEMU = ROOT / "work/qemu-s5m2/build/qemu-system-aarch64"
qmp = run_path(str(TOOLS / "observe-camera.py"))["qmp"]


def python_tool(name, *arguments, env=None):
    subprocess.run([sys.executable, "-B", TOOLS / name, *arguments], check=True, env=env)


def boot_arguments(firmware, output, env):
    if firmware is None or firmware == STOCK_NAND:
        if not STOCK_NAND.is_file() or not STOCK_PAYLOAD.is_file():
            python_tool("prepare-runtime.py", env=env)
        return [], STOCK_NAND, []
    if not firmware.is_file():
        raise ValueError(f"找不到固件文件：{firmware}")
    if firmware.stat().st_size == NAND_SIZE:
        return [], firmware, ["--boot-from-nand"]
    with firmware.open("rb") as stream:
        header = stream.read(28)
    if header[12:28].split(b"\0", 1)[0] != b"MC8223":
        raise ValueError("请选择 DC-S5M2 的 V3.6 / V3.7 更新包或完整的原始 NAND 镜像")
    boot = output / "firmware"
    boot.mkdir()
    with tempfile.TemporaryDirectory(dir=output) as plain:
        python_tool("v37-nand.py", firmware, boot, boot / "nand.raw",
                    env={**env, "S5M2_PLAIN_CACHE": plain})
        extract_program((Path(plain) / "program.bin").read_bytes(), boot)
    return ["--kernel", boot / "kernel.bin"], boot / "nand.raw", [
        "--dtb", boot / "camera.dtb",
        "--rtos", boot / "rtos.bin", "--rtos-payload", boot / "06_compress_pr.bin",
        "--rootfs1", boot / "rfs1.image", "--rootfs2", boot / "rfs2.image",
    ]


@contextmanager
def monitor(path, vm):
    with socket.socket(socket.AF_UNIX) as sock:
        deadline = time.monotonic() + 20
        while True:
            if vm.poll() is not None:
                raise RuntimeError(f"QEMU 在启动时退出（状态 {vm.returncode}）")
            try:
                sock.connect(str(path))
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待 QEMU 套接字超时") from None
                time.sleep(.15)
        sock.settimeout(15)
        with sock.makefile("rwb", buffering=0) as stream:
            greeting = stream.readline()
            if not greeting or "QMP" not in json.loads(greeting):
                raise RuntimeError("QEMU 未返回有效的握手消息")
            command = partial(qmp, stream)
            command("qmp_capabilities")
            yield command


def stop(vm):
    if vm.poll() is None:
        try:
            os.killpg(vm.pid, signal.SIGTERM)
            vm.wait(timeout=5)
        except ProcessLookupError:
            vm.wait()
        except subprocess.TimeoutExpired:
            os.killpg(vm.pid, signal.SIGKILL)
            vm.wait()


def wait_for_input(vm, uart):
    # The RTOS draws the time-zone prompt before Linux releases the initial
    # MENU/SET scan. Both supported releases log the userspace startup event.
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if vm.poll() is not None:
            raise RuntimeError(f"QEMU 在启动时退出（状态 {vm.returncode}）")
        if uart.is_file() and b"bootup done" in uart.read_bytes():
            return
        time.sleep(.25)
    raise RuntimeError("等待固件完成开机超时")


def launch(firmware, headless, settings_path):
    output_root = ROOT / "work/launch"
    output_root.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="run-", dir=output_root))
    print(f"本次运行文件：{output}", flush=True)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("S5M2_") or key == "S5M2_ALLOW_CUSTOM_BLOCK"}
    if sys.platform == "darwin" and which("fdtput", path=env.get("PATH")) is None:
        env["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{os.defpath}:{env.get('PATH', '')}"
    uart = output / "uart.log"
    env["S5M2_LOG"] = str(uart)
    qemu = Path(env.get("QEMU", DEFAULT_QEMU))
    if qemu == DEFAULT_QEMU and (not os.access(qemu, os.X_OK) or
                                 (EMULATOR / "qemu/s5m2.c").stat().st_mtime_ns > qemu.stat().st_mtime_ns):
        subprocess.run([EMULATOR / "build.sh"], check=True, env=env)
    kernel, nand, components = boot_arguments(firmware, output, env)
    digest = firmware_digest(firmware or STOCK_NAND)
    if settings_path is None:
        name = "stock-v37" if nand == STOCK_NAND else digest.hex()
        settings_path = ROOT / "work/settings" / f"{name}.eep"
    card = output / "slot1.raw"
    python_tool("make-sd-card.py", card)
    log = output / "qemu.log"
    screenshot = output / "menu.ppm"
    with profile_lock(settings_path), tempfile.TemporaryDirectory(prefix="s5m2-launch.", dir="/tmp") as temp:
        scratch = Path(temp)
        eeprom, rtc_offset = load_profile(settings_path, digest)
        if eeprom is not None:
            restore_nand(nand, scratch / "nand.raw", eeprom)
            nand = scratch / "nand.raw"
            print(f"已将设置载入本次 NAND：{settings_path}", flush=True)
        eeprom_output = scratch / "eeprom.bin"
        rtc_output = scratch / "rtc.txt"
        env["S5M2_EEPROM_OW_OUT"] = str(eeprom_output)
        env["S5M2_RTC_OUT"] = str(rtc_output)
        if rtc_offset is not None:
            env["S5M2_RTC_OFFSET"] = str(rtc_offset)
        qmp_socket = scratch / "qmp"
        display = ["--display", "none"] if headless else []
        with log.open("wb") as console:
            vm = subprocess.Popen(
                [EMULATOR / "run.sh", *kernel, "--camera-ui", "--nand-raw", nand, *components,
                 "--sd-image", card, *display, "--qemu-args", "-qmp",
                 f"unix:{qmp_socket},server=on,wait=off"],
                env=env, stdin=subprocess.DEVNULL, stdout=console, stderr=subprocess.STDOUT,
                start_new_session=True)
        ready = False
        try:
            print("正在启动相机并准备打开主菜单…", flush=True)
            wait_for_input(vm, uart)
            with monitor(qmp_socket, vm) as command:
                menu = CameraMenu(command, screenshot)
                if eeprom is None:
                    menu.setup_simplified_chinese()
                else:
                    menu.open()
                ready = True
                if headless:
                    command("quit")
            print(f"已进入主菜单：{screenshot}", flush=True)
            if headless:
                return vm.wait()
            if sys.platform == "darwin":
                subprocess.run([EMULATOR / "rear-controls/open.sh", qmp_socket], check=True)
            return vm.wait()
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
            raise RuntimeError(f"{error}\n启动日志：{log}\n最后一帧：{screenshot}") from error
        finally:
            stop(vm)
            if ready:
                try:
                    rtc = rtc_output.read_text().strip()
                    save_profile(settings_path, digest, eeprom_output.read_bytes(),
                                 int(rtc) if rtc else None)
                except (OSError, ValueError) as error:
                    raise RuntimeError(f"未能保存相机设置：{error}\n启动日志：{log}") from error
                print(f"已保存相机设置：{settings_path}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="挂载 NAND 与 SD 卡，启动到原厂简体中文菜单")
    parser.add_argument("firmware", nargs="?", type=Path,
                        help="DC-S5M2 更新包或完整原始 NAND，默认使用随仓库提供的 V3.7")
    parser.add_argument("--headless", action="store_true", help="使用无窗口模式验证启动")
    parser.add_argument("--settings", type=Path, help="指定 EEPROM 和 RTC 设置的保存和载入路径")
    args = parser.parse_args()
    try:
        return launch(args.firmware.resolve() if args.firmware else None, args.headless,
                      args.settings.resolve() if args.settings else None)
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    sys.exit(main())
