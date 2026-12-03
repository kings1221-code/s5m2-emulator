#!/bin/bash
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
"$HERE/build.sh" --if-needed
exec open -n "$HERE/../../work/S5M2 Rear Controls.app" --args --s5m2-qmp "$1"
