"""Send one camera input to a local S5M2 QMP socket."""
import argparse
from contextlib import contextmanager
from functools import partial
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import socket
import sys
import time

observer = Path(__file__).with_name("observe-camera.py")
if not observer.exists():
    observer = Path(__file__).resolve().parents[1] / "tools/observe-camera.py"
spec = spec_from_file_location("observe_camera", observer)
monitor = module_from_spec(spec)
spec.loader.exec_module(monitor)

KEYS = {"half-shutter": "spc", "shutter": "f",
        "play": "backspace", "quick": "tab", "menu": "ret", "display": "d",
        "back": "esc", "left": "left", "right": "right", "up": "up", "down": "down"}
WHEEL = {"previous": "wheel-up", "next": "wheel-down"}


@contextmanager
def connect(path):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect(str(path))
        with sock.makefile("rwb", buffering=0) as stream:
            greeting = stream.readline()
            if not greeting:
                raise ConnectionError("QEMU 已关闭 QMP 连接")
            if "QMP" not in json.loads(greeting):
                raise ValueError("未收到 QMP 握手")
            command = partial(monitor.qmp, stream)
            command("qmp_capabilities")
            if command("qom-get", path="/machine", property="type") != "s5m2-machine":
                raise ValueError("请选择 S5M2 模拟器")
            yield command


def send(command, control):
    if control in KEYS:
        command("send-key", keys=[{"type": "qcode", "data": KEYS[control]}],
                **{"hold-time": 200})
    else:
        events = [{"type": "btn", "data": {"button": WHEEL[control], "down": pressed}}
                  for pressed in (True, False)]
        command("input-send-event", events=events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", type=Path)
    parser.add_argument("control", choices=["status", *KEYS, *WHEEL])
    parser.add_argument("--wait", action="store_true", help="wait briefly for QEMU startup")
    args = parser.parse_args()
    if args.wait and args.control != "status":
        parser.error("--wait is only available with status")

    deadline = time.monotonic() + 15 if args.wait else 0
    try:
        while True:
            try:
                with connect(args.socket) as command:
                    if not command("query-status")["running"]:
                        raise ValueError("QEMU 已暂停")
                    if args.control != "status":
                        send(command, args.control)
                        time.sleep(.3)  # Let the firmware observe release before another press.
                    return
            except (FileNotFoundError, ConnectionError, TimeoutError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.2)
    except (FileNotFoundError, ConnectionRefusedError):
        sys.exit(f"无法连接 S5M2（{args.socket}）。请确认对应的模拟器正在运行。")
    except TimeoutError:
        sys.exit(f"S5M2 QMP 连接超时（{args.socket}）")
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
