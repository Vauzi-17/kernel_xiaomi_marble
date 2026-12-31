#!/usr/bin/env python3
"""Put the untouched recovery of the phone behind a 6.18 kernel, to start it once with fastboot boot.

The bootloader joins the same parts by itself once that kernel is installed in boot_a, so this shows
in advance whether the recovery works there. Nothing in the ramdisk is changed or added.

Usage: recovery_plain.py ROM_BOOT RECOVERY IMAGE OUT GUARD
  ROM_BOOT  header to keep (OS version and patch level)
  GUARD     write guard of the kernel: ro (no user data) or use (like the installed kernel).
            A kernel that does not know "use" takes it as ro; /proc/marble_guard shows the mode.
"""
from pathlib import Path
import struct
import sys

if len(sys.argv) != 6 or sys.argv[5] not in ("ro", "use"):
    raise SystemExit(__doc__)
rom, recovery, kernel, out = (Path(x) for x in sys.argv[1:5])
head, source, image = bytearray(rom.read_bytes()[:4096]), recovery.read_bytes(), kernel.read_bytes()
pad = lambda data: data + b"\0" * (-len(data) % 4096)
size, length = struct.unpack_from("<2I", source, 8)
if head[:8] != b"ANDROID!" or source[:8] != b"ANDROID!" or size or image[56:60] != b"ARMd":
    raise SystemExit("wrong input file")
if struct.unpack_from("<I", head, 40)[0] != 4 or struct.unpack_from("<I", source, 40)[0] != 4:
    raise SystemExit("header version 4 expected")
if b"marble-guard" not in image:
    raise SystemExit("this kernel has no write guard")
ramdisk = source[4096:4096 + length]
struct.pack_into("<2I", head, 8, len(image), length)
# Until 6.18 is installed, a restart has to end in fastboot: boot_a holds another kernel.
# After ten minutes the kernel does that by itself, in case neither the screen nor USB works.
struct.pack_into("<1536s", head, 44, b"panic=5 qcom_dload_mode.download_mode=0 msm_drm.marble_no_splash=1 "
                 b"qcom_reboot_reason.always_fastboot=1 marble_guard_limit=600 marble_guard=" + sys.argv[5].encode())
struct.pack_into("<I", head, 1580, 0)
out.write_bytes(bytes(head) + pad(image) + pad(ramdisk))
print(f"{out}: kernel {len(image)}, ramdisk {length} as in {recovery}, guard {sys.argv[5]}")
