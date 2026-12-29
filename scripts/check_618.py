#!/usr/bin/env python3
"""Check the 6.18 build.

check_618.py config REFERENCE CONFIG   compare the final config with the port's reference
check_618.py modules TREE DIST         strip, sign and check the modules, then measure them
"""
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys

# 32-bit vendor services and apps, /data encryption, the ROM's file systems, crash logs.
REQUIRED = """CONFIG_COMPAT=y CONFIG_DM_DEFAULT_KEY=y CONFIG_FS_ENCRYPTION=y
CONFIG_FS_ENCRYPTION_INLINE_CRYPT=y CONFIG_BLK_INLINE_ENCRYPTION=y CONFIG_SCSI_UFS_CRYPTO=y
CONFIG_QCOM_INLINE_CRYPTO_ENGINE=m CONFIG_F2FS_FS=y CONFIG_EXT4_FS=y CONFIG_EROFS_FS=y
CONFIG_OVERLAY_FS=y CONFIG_PSTORE_CONSOLE=y CONFIG_PSTORE_RAM=y CONFIG_MTD_BLOCK2MTD=m
CONFIG_MTD_OOPS=m CONFIG_SWAP=y CONFIG_CGROUP_FREEZER=y CONFIG_ARM64_4K_PAGES=y""".split()
# Tool versions are allowed to differ; everything else should match the reference.
TOOLS = re.compile(r"CONFIG_(CC|LD|AS|LLD|CLANG|GCC|RUSTC?|RUSTC_LLVM|BINDGEN|PAHOLE)_\w*VERSION\w*")
RECOVERY_B = 104_857_600


def options(path):
    found = {}
    for line in Path(path).read_text().splitlines():
        if match := re.match(r"(CONFIG_\w+)=(.*)", line) or re.match(r"# (CONFIG_\w+) (is not set)", line):
            found[match[1]] = match[2]
    return found


def check_config(reference, final):
    ref, got = options(reference), options(final)
    drift = [k for k in sorted(ref.keys() | got.keys())
             if ref.get(k, "is not set") != got.get(k, "is not set") and not TOOLS.match(k)]
    for key in drift:
        print(f"  {key}: reference {ref.get(key)}, here {got.get(key)}")
    missing = [line for line in REQUIRED if got.get(line.split("=")[0]) != line.split("=")[1]]
    print(f"config: {len(drift)} options differ from the reference, required missing: {missing or 'none'}")
    return bool(missing)


def names(path):
    return [Path(line).name for line in path.read_text().split()]


def check_modules(tree, dist):
    out = tree / "out"
    release = (out / "include/config/kernel.release").read_text().strip()
    early = names(tree / "config/vendor_boot.modules")
    wanted = sorted(set(early) | set(names(tree / "config/vendor_dlkm.modules")))
    # The vendor copy wins when the kernel tree builds a module of the same name.
    built, twice = {}, []
    for mod in sorted(out.rglob("*.ko"), key=lambda m: m.is_relative_to(out / "ext")):
        if mod.name in built:
            twice.append(mod.name)
        built[mod.name] = mod
    print(f"built twice: {twice or 'none'}")
    absent = [n for n in wanted if n not in built]
    print(f"kernel: {release}, Image {(dist / 'Image').stat().st_size} bytes")
    print(f"modules: {len(built)} built, {len(wanted)} wanted ({len(early)} early), missing: {absent or 'none'}")

    stage = dist / "stage/lib/modules" / release
    stage.mkdir(parents=True)
    key, cert = out / "certs/signing_key.pem", out / "certs/signing_key.x509"
    bad_magic = []
    for name in wanted:
        if name in absent:
            continue
        target = stage / name
        shutil.copyfile(built[name], target)
        sp.run(["llvm-strip", "--strip-debug", target], check=True)
        sp.run([out / "scripts/sign-file", "sha1", key, cert, target], check=True)
        magic = sp.check_output(["modinfo", "-F", "vermagic", target], text=True)
        if not magic.startswith(release + " "):
            bad_magic.append(name)
    print(f"vermagic: {len(bad_magic)} wrong {bad_magic or ''}".rstrip())

    # depmod compares every imported symbol and its CRC with what the kernel and modules export.
    symvers = dist / "Module.symvers"
    tables = [out / "Module.symvers", *sorted(out.glob("ext/*/Module.symvers"))]
    symvers.write_text("".join(t.read_text() for t in tables))
    (stage / "modules.order").touch()
    for name in ("modules.builtin", "modules.builtin.modinfo"):
        shutil.copyfile(out / name, stage / name)
    result = sp.run(["/sbin/depmod", "-e", "-E", symvers, "-b", dist / "stage", release],
                    text=True, capture_output=True)
    problems = [line for line in (result.stdout + result.stderr).splitlines() if line.strip()]
    print(f"symbols: depmod exit {result.returncode}, {len(problems)} problems")
    print("\n".join("  " + line for line in problems[:40]))

    files = sorted(stage.glob("*.ko"), key=lambda f: -f.stat().st_size)
    total = sum(f.stat().st_size for f in files)
    print(f"size: {total} bytes stripped, recovery_b has {RECOVERY_B}")
    for mod in files[:8]:
        print(f"  {mod.stat().st_size:>10} {mod.name}")
    image = dist / "modules.erofs"
    sp.run(["mkfs.erofs", "-zlz4hc,12", "-C65536", image, stage], check=True, stdout=sp.DEVNULL)
    print(f"size as compressed EROFS: {image.stat().st_size} bytes")
    image.unlink()
    for name in ("ukee.dtb", "marble-sm7475-pm8008-overlay.dtbo"):
        print(sp.check_output(["sha256sum", dist / name], text=True).split()[0], name)
    sp.run(["tar", "-I", "zstd -T0 -10", "-cf", dist / "modules.tar.zst", "-C", dist / "stage", "lib"], check=True)
    shutil.rmtree(dist / "stage")
    return bool(absent or bad_magic or problems or result.returncode)


mode, first, second = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
sys.exit({"config": check_config, "modules": check_modules}[mode](first, second))
