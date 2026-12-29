#!/usr/bin/env bash
# Assemble a boot image with the mini ramdisk, for `fastboot boot`.
# Usage: build.sh ROM_BOOT IMAGE EXTRA_KO_DIR BUSYBOX OUT
# NDK_CLANG must point to an Android NDK clang (r27 was used).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
rom=$1 image=$2 extra=$3 busybox=$4 out=$5
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
mkdir -p "$dir"/{bin,extra,proc,sys,dev,config,tmp}
native() { command -v cygpath > /dev/null && cygpath -m "$1" || echo "$1"; }
"$NDK_CLANG" --target=aarch64-linux-android30 -static -O2 -Wall -s \
  "$(native "$here/init.c")" -o "$(native "$dir/init")"
cp "$dir/init" "$dir/bin/fastboot"
cp "$busybox" "$dir/bin/busybox"
grep -v "^#" "$here/usb.load" > "$dir/usb.load"
cp "$here/report.sh" "$dir/"
cp "$extra"/{block2mtd,mtdoops}.ko "$dir/extra/"
python "$(native "$here/../scripts/vboot_tool.py")" boot "$rom" "$image" "$out" \
  --ramdisk "$(native "$dir")" --cmdline "panic=10"
