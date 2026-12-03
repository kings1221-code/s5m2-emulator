#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"

if [[ $# -eq 0 ]]; then
    if ! firmware="$(osascript <<'APPLESCRIPT'
try
    return POSIX path of (choose file with prompt "选择 DC-S5M2 固件更新包或原始 NAND 镜像")
on error number -128
    return ""
end try
APPLESCRIPT
)"; then
        exit 1
    fi
    [[ -n "$firmware" ]] || exit 0
    set -- "$firmware"
fi

exec python3 -B "$HERE/emulator/tools/launch_camera.py" "$@"
