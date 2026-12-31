#!/usr/bin/env bash
# Boot a finished build in QEMU: qemu_boot.sh BUILD_DIR LOG [CMDLINE]. Exit 1 if the last step is not reached.
# There is no phone hardware here. This finds a kernel that dies on its own: at the start, when KernelSU
# changes the SELinux policy, or when an early module is loaded.
set -euo pipefail
build=$1 log=$2 extra=${3:-}
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
mkdir -p "$work"/{root/system/bin,root/modules,modules}
aarch64-linux-gnu-gcc -static -O2 -Wall -o "$work/root/init" "$here/qemu_init.c"
cp "$work/root/init" "$work/root/system/bin/init"
secilc -M true -c 30 -o "$work/root/policy" -f /dev/null "$here/qemu_policy.cil"
zstd -dc "$build/modules.tar.zst" | tar -xf - -C "$work/modules"
grep -v '^#' "$here/../boot-6.18/modules.load.vendor_boot" | tr -d '\r' | sed '/^$/d' > "$work/root/modules/order"
while read -r m; do
  cp "$(find "$work/modules" -name "$m" -print -quit)" "$work/root/modules/"
done < "$work/root/modules/order"
if [ -e "$build/marble_sleep_test.ko" ]; then cp "$build/marble_sleep_test.ko" "$work/root/modules/"; fi
(cd "$work/root" && find . | cpio -o -H newc --quiet > ../initrd.cpio)
timeout 170 qemu-system-aarch64 -M virt,gic-version=3 -cpu cortex-a710 -smp 4 -m 3072 -nographic -nic none -no-reboot \
  -kernel "$build/Image" -initrd "$work/initrd.cpio" \
  -append "earlycon=pl011,0x9000000 console=ttyAMA0 loglevel=8 ignore_loglevel panic=2 kpti=0 $extra" \
  < /dev/null > "$log" 2>&1 || true
if grep -aq "TEST finished" "$log"; then echo "boot test: passed"; else
  echo "boot test: NOT finished, last lines:"; tail -90 "$log"; exit 1
fi
