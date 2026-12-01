#!/bin/bash
# Build a diagnostic root filesystem from the bundled V3.7 SquashFS image.
# Usage: mkdiag-rootfs.sh INIT-SCRIPT OUTPUT.image [mksquashfs options...]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
[[ $# -ge 2 ]] || { echo "usage: $0 INIT-SCRIPT OUTPUT.image [mksquashfs options...]" >&2; exit 2; }
INIT="$1"; OUT="$2"; shift 2
[[ -f "$INIT" ]] || { echo "ERROR: init script not found: $INIT" >&2; exit 1; }

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir "$STAGE/root"
if [[ -n "${S5M2_DIAG_SRC:-}" ]]; then
    cp -a "$S5M2_DIAG_SRC/." "$STAGE/root/"
    DEVICE_DEFS=(-p "dev/console c 666 0 0 5 1" -p "dev/null c 666 0 0 1 3"
                 -p "dev/zero c 666 0 0 1 5" -p "dev/kmsg c 600 0 0 1 11")
else
    # A pseudo file preserves links and device nodes without root privileges.
    unsquashfs -no-progress -pf "$STAGE/stock.pseudo" "$REPO/artifacts/ram/rfs1.image" >/dev/null
    DEVICE_DEFS=(-pf "$STAGE/stock.pseudo")
fi
cp "$INIT" "$STAGE/root/s5m2-diagnostic-init"
chmod 755 "$STAGE/root/s5m2-diagnostic-init"

mksquashfs "$STAGE/root" "$OUT" -noappend -comp lzo -no-progress -no-exports -no-xattrs \
    "${DEVICE_DEFS[@]}" -p "dev/tty c 666 0 0 5 0" \
    "$@" > /dev/null
echo "$OUT"
