#!/usr/bin/env python3
"""Check 6.6 build output against what this phone and its Android 16 vendor need."""
from pathlib import Path
import subprocess
import sys

# 32-bit vendor services and apps, /data encryption, and the ROM's file systems.
REQUIRED = """CONFIG_COMPAT=y CONFIG_DM_DEFAULT_KEY=y CONFIG_FS_ENCRYPTION=y
CONFIG_FS_ENCRYPTION_INLINE_CRYPT=y CONFIG_BLK_INLINE_ENCRYPTION=y CONFIG_SCSI_UFS_CRYPTO=y
CONFIG_SCSI_UFS_CRYPTO_QTI=m CONFIG_F2FS_FS=y CONFIG_EXT4_FS=y CONFIG_OVERLAY_FS=y
CONFIG_PSTORE_CONSOLE=y CONFIG_PSTORE_RAM=y CONFIG_SWAP=y CONFIG_CGROUP_FREEZER=y""".split()
# Free space left in the dynamic partition group for a separate module partition.
FREE_BYTES = 387_000_000

dist = Path(sys.argv[1])
config = set((dist / ".config").read_text().splitlines())
missing = [line for line in REQUIRED if line not in config]
print(f"config: {len(REQUIRED)} required options, {len(missing)} missing {missing or ''}".rstrip())

modules = list((dist / "modules").rglob("*.ko"))
total = sum(m.stat().st_size for m in modules)
print(f"modules: {len(modules)} files, {total} bytes, partition room {FREE_BYTES}")
for mod in sorted(modules, key=lambda m: -m.stat().st_size)[:8]:
    print(f"  {mod.stat().st_size:>10} {mod.name}")
# modinfo -F depends lists module names, so every one must exist in this build.
names = {m.stem.replace("-", "_") for m in modules}
absent = set()
for mod in modules:
    deps = subprocess.check_output(["modinfo", "-F", "depends", mod], text=True).strip()
    absent |= {d for d in deps.split(",") if d and d.replace("-", "_") not in names}
print(f"dependencies: {len(absent)} not built {sorted(absent) or ''}".rstrip())
print(f"image: {(dist / 'Image').stat().st_size} bytes")
sys.exit(bool(missing or absent or total > FREE_BYTES or not modules))
