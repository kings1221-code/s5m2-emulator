#!/bin/bash
# Smoke-test the s5m2 machine: runs a hand-assembled payload that only uses
# architectural features + semihosting, so it needs no peripheral models.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
QEMU="${QEMU:-$REPO/work/qemu-s5m2/build/qemu-system-aarch64}"
BIN="${BIN:-/tmp/s5m2_boot_test.bin}"

python3 "$HERE/asm_boot_test.py" "$BIN" >/dev/null
echo "--- qemu -M s5m2 ---"
exec "$QEMU" \
    -M s5m2 -m 160M -nographic -monitor none -serial none \
    -device loader,file="$BIN",addr=0x403880000,force-raw=on \
    -device loader,addr=0x403880000,cpu-num=0 \
    -semihosting-config enable=on,target=native
