#!/usr/bin/env bash
# Boot a kernel Image in QEMU with a tiny init: qemu_boot.sh IMAGE LOG [CMDLINE]. Exit 1 if init is not reached.
# There is no phone hardware here. This only finds a kernel that dies before its first program runs.
set -euo pipefail
image=$1 log=$2 extra=${3:-}
work=$(mktemp -d)
cat > "$work/init.c" <<'C'
#include <fcntl.h>
#include <stdio.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <unistd.h>
int main(void)
{
	mkdir("/proc", 0755);
	mkdir("/dev", 0755);
	mount("proc", "/proc", "proc", 0, "");
	mount("dev", "/dev", "devtmpfs", 0, "");
	/* The built-in command line sends /dev/console to ttynull. */
	int fd = open("/dev/ttyAMA0", O_RDWR);
	dprintf(fd, "\nQEMU_BOOT_OK\n");
	sleep(3);
	sync();
	reboot(RB_POWER_OFF);
	return 0;
}
C
aarch64-linux-gnu-gcc -static -O2 -o "$work/init" "$work/init.c"
(cd "$work" && echo init | cpio -o -H newc --quiet > initrd.cpio)
timeout 150 qemu-system-aarch64 -M virt,gic-version=3 -cpu cortex-a710 -smp 4 -m 2048 -nographic -nic none -no-reboot \
  -kernel "$image" -initrd "$work/initrd.cpio" \
  -append "earlycon=pl011,0x9000000 console=ttyAMA0 loglevel=8 ignore_loglevel panic=2 kpti=0 $extra" \
  < /dev/null > "$log" 2>&1 || true
if grep -q QEMU_BOOT_OK "$log"; then echo "boot test: init reached"; else
  echo "boot test: init NOT reached, last lines:"; tail -90 "$log"; exit 1
fi
