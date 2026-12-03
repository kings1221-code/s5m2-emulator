#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
exec python3 -B "$HERE/emulator/tools/launch_camera.py" "$@"
