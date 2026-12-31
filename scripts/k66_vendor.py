#!/usr/bin/env python3
"""Lay out the partition that Android 16 needs next to kernel 6.6 or 6.18.

It is mounted as /vendor_dlkm (modules) and its overlay/vendor directory is stacked on the
ROM's /vendor, so neither of the ROM's own partitions changes.

Usage: k66_vendor.py ARTIFACTS ROM_ETC DSP_BLOBS OUT --data ram|real|session [--kernel 6.6|6.18]
       [--boot-hal FILE] [--extra DIR]
  ROM_ETC    copy of the ROM's /vendor/etc files that are edited here
  DSP_BLOBS  FastRPC libraries and daemons for 6.6 (proprietary, not in this repository)
  --data     ram: a new /data in memory. real: the phone's own. session: the phone's own, but f2fs
             drops everything that was written when /data is unmounted or the phone restarts, the
             calibration partitions are read-only and the modem stays off.
  --boot-hal the ROM's android.hardware.boot-service.qti, needed for a session (proprietary)
  --kernel   6.18 keeps its modules in recovery_b, so the installed 6.6 system in boot_b stays whole.
Writes OUT/tree, OUT/fs_config, OUT/file_contexts and OUT/fstab.first_stage.
"""
import argparse
from pathlib import Path
import re
import runpy
import shutil
import sys

root = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser()
for name in ("artifacts", "rom_etc", "dsp", "out"):
    p.add_argument(name, type=Path)
p.add_argument("--data", choices=("ram", "real", "session", "keep"), required=True)
p.add_argument("--kernel", choices=("6.6", "6.18"), default="6.6")
p.add_argument("--adb-key", type=Path, help="public key to trust, only for /data in RAM")
p.add_argument("--boot-hal", type=Path, help="the ROM's boot control service, for session and keep")
p.add_argument("--modem-ram", type=Path, help="the ROM's vendor.qti.rmt_storage.rc: the modem can be started by hand in a session")
p.add_argument("--extra", type=Path, help="bin/ and etc/ files that replace the ROM's for one experiment")
args = p.parse_args()
if (args.data in ("session", "keep")) != bool(args.boot_hal):
    raise SystemExit("--boot-hal belongs to --data session and keep")
if args.modem_ram and args.data not in ("session", "keep"):
    raise SystemExit("--modem-ram is only for session and keep")
sys.argv = ["vboot_tool.py"]
vboot = runpy.run_path(str(root / "scripts/vboot_tool.py"), run_name="library")

if args.kernel == "6.18" and args.data == "ram":
    # recovery_b holds the modules then, and a throwaway /data once cleared the phone's PIN record.
    raise SystemExit("kernel 6.18 is only for the real /data")
lists = root / f"boot-{args.kernel}"
# 192 MB and 100 MB, both unused: slot B is never booted.
MODULES = "/dev/block/by-name/" + ("boot_b" if args.kernel == "6.6" else "recovery_b")
METADATA = "/dev/block/by-name/recovery_b"  # stands in for /metadata while /data is in RAM
tree = args.out / "tree"
shutil.rmtree(tree, ignore_errors=True)
meta = {}


def add(path, body, label="vendor_file", mode=0o644, group="root"):
    target = tree / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    meta[path] = ("root", group, mode, label)


def text(path):
    return (args.rom_etc / path).read_text(encoding="utf-8").replace("\r", "")


def once(body, old, new):
    if body.count(old) != 1:
        raise SystemExit(f"expected exactly one {old!r}")
    return body.replace(old, new)


# Modules
modules = {f.name: f.read_bytes() for f in args.artifacts.rglob("*.ko")}
dep, alias, soft = vboot["module_index"](modules)
names = [x for x in (lists / "modules.load").read_text().split("\n") if x and x[0] != "#"]
# GKI modules that LineageOS keeps in system_dlkm. All but the first two are built into the
# 5.10 kernel, and netmgrd (mobile data) does not start without tipc.
names += [x + ".ko" for x in """zram block2mtd tipc rfkill
    slhc ppp_generic bsd_comp ppp_deflate ppp_mppe pppox pptp l2tp_core l2tp_ppp
    mii usbnet cdc_ether cdc_eem cdc_ncm aqc111 r8152 rtl8150 cdc-acm""".split()]
absent = [x for x in names if Path(x).name not in modules]
if absent:
    raise SystemExit(f"not built: {absent}")
for name, body in modules.items():
    add(f"lib/modules/{name}", body)
for name, body in (("load", "\n".join(Path(x).name for x in names) + "\n"),
                   ("dep", dep.replace("/lib/modules/", "/vendor_dlkm/lib/modules/")),
                   ("alias", alias), ("softdep", soft),
                   ("blocklist", (lists / "modules.blocklist").read_text())):
    add(f"lib/modules/modules.{name}", body.encode())

# File systems
def session(line):
    """The same mount for a session that leaves nothing behind."""
    field = line.split()
    if len(field) != 5 or line[0] == "#":
        return line
    options, flags = field[3].split(","), field[4].split(",")
    if field[1] == "/data":
        options.remove("discard")
        # One checkpoint at the start and none after it, without moving any old block.
        options += ["nodiscard", "background_gc=off", "checkpoint=disable:100%"]
        flags.remove("checkpoint=fs")
        flags.remove("check")
    elif field[1] == "/metadata":
        options.remove("discard")
    elif field[1] in ("/mnt/vendor/persist", "/mnt/vendor/qmcs"):
        # ext4 would still replay its journal, which is a write.
        options[:0] = ["ro", "noload"] if field[2] == "ext4" else ["ro"]
        flags.remove("check")
    else:
        return line
    return " ".join(field[:3] + [",".join(options), ",".join(flags)])


def keep(line):
    """The ROM's own mounts for a session that stays, without what marble_guard=keep refuses."""
    field = line.split()
    if len(field) != 5 or line[0] == "#":
        return line
    options, flags = field[3].split(","), field[4].split(",")
    if field[1] == "/data":
        # Discards cannot be undone. Checkpoints of vold would need the partition table.
        options[options.index("discard")] = "nodiscard"
        flags.remove("checkpoint=fs")
    elif field[1] == "/metadata":
        options.remove("discard")
    elif field[1] == "/mnt/vendor/qmcs":
        options[:0] = ["ro", "noload"] if field[2] == "ext4" else ["ro"]
        flags.remove("check")
    else:
        return line
    return " ".join(field[:3] + [",".join(options), ",".join(flags)])


def fstab(body):
    lines = []
    # The 5.10 device tree names the vbmeta partitions for init. The 6.6 one does not.
    body = re.sub(r"\bavb(?=,|$)", "avb=vbmeta", body, flags=re.M)
    for line in body.split("\n"):
        if args.data == "session":
            line = session(line)
        elif args.data == "keep":
            line = keep(line)
        mount = (line.split() + ["", ""])[1] if line and line[0] != "#" else ""
        if mount == "/vendor_dlkm":
            lines.append(f"{MODULES} /vendor_dlkm ext4 ro,barrier=1 wait,first_stage_mount")
            for part in ("vendor", "product") if args.adb_key else ("vendor",):
                lines.append(f"overlay /{part} overlay ro,lowerdir=/vendor_dlkm/overlay/{part}:/{part} first_stage_mount")
        elif args.data == "ram" and mount == "/metadata":
            lines.append(line.replace("/dev/block/by-name/metadata", METADATA))
        elif args.data == "ram" and mount == "/data":
            lines.append("/dev/block/ram0 /data ext4 noatime,nosuid,nodev latemount,wait,check,formattable")
        elif mount == "/misc":
            # The boot control HAL needs one, and vold waits for that HAL. A copy in RAM also
            # means that nothing can ask the bootloader for recovery during a test.
            lines.append(line.replace("/dev/block/bootdevice/by-name/misc", "/dev/block/ram1"))
        else:
            lines.append(line)
    result = "\n".join(lines)
    if args.data != "ram":
        # A kernel that cannot read a partition must fail, never format it.
        result = result.replace(",formattable", "")
    if args.data == "ram" and re.search(r"by-name/(userdata|metadata|misc)\b", result):
        raise SystemExit("the RAM variant still refers to userdata, metadata or misc")
    if args.data != "ram" and ("formattable" in result or "by-name/misc" in result):
        raise SystemExit("the test must not be able to format /data or request recovery")
    if args.data != "ram" and (result.count("by-name/userdata"), result.count("by-name/metadata ")) != (1, 1):
        raise SystemExit("real /data must come with the real /metadata")
    if args.data == "session" and (result.count("checkpoint=disable:100%"), result.count("checkpoint=fs"),
                                   len(re.findall(r"^\S+/(?:persist|qmcs) \S+ \S+ ro,", result, re.M))) != (1, 0, 2):
        raise SystemExit("the session would leave something behind")
    data_line = (re.findall(r"^\S+ /data f2fs (\S+ \S+)$", result, re.M) + [""])[0]
    if args.data == "keep" and (not re.search(r"\bnodiscard\b", data_line) or "checkpoint=" in data_line or
                                not re.search(r"^\S+/qmcs \S+ \S+ ro,", result, re.M) and "/qmcs" in result):
        raise SystemExit("unexpected mounts for keep")
    return result


vendor = "overlay/vendor/"
config = "vendor_configs_file"
new_fstab = fstab(text("fstab.qcom"))
add(vendor + "etc/fstab.qcom", new_fstab.encode(), config)
args.out.mkdir(exist_ok=True, parents=True)
(args.out / "fstab.first_stage").write_bytes(new_fstab.encode())

# The PD mapper is part of the kernel in 6.6.
target = text("init/hw/init.target.rc")
unused = ["pd_mapper"]
if args.data == "session" or args.modem_ram:
    # The peripheral manager starts the modem, which then saves its settings through rmt_storage.
    if args.modem_ram:
        # Nothing starts by itself. A script first points the modem's partitions to copies in RAM.
        target = once(target, "service vendor.per_mgr /vendor/bin/pm-service\n",
                      "service vendor.per_mgr /vendor/bin/pm-service\n    disabled\n")
        rmt, count = re.subn(r"(?m)^(service vendor\.rmt_storage .*\n)", r"\1    disabled\n",
                             args.modem_ram.read_text(encoding="utf-8").replace("\r", ""))
        if count != 1 or re.search(r"(?m)^\s+start vendor\.rmt_storage", rmt):
            raise SystemExit("unexpected vendor.qti.rmt_storage.rc")
    else:
        unused += ["per_mgr", "per_proxy"]
        rmt = "# not used: the modem stays off\n"
    add(vendor + "etc/init/vendor.qti.rmt_storage.rc", rmt.encode(), config)
if args.boot_hal:
    # At the end of the boot vold has this slot marked as successful, which is a write to the
    # partition table. The write guard refuses it, and Android then restarts the phone with
    # "Checkpoint commit failed". So markBootSuccessful() only answers yes here.
    # mov x19, x8; bl mark_boot_successful -> mov w0, wzr; cbz w0
    old = bytes.fromhex("f30308aab8f4ff97c0000034a1fffff0")
    hal = args.boot_hal.read_bytes()
    if hal.count(old) != 1:
        raise SystemExit("boot control service: unknown version")
    add(vendor + "bin/hw/android.hardware.boot-service.qti",
        hal.replace(old, old[:4] + bytes.fromhex("e0031f2a") + old[8:]), "hal_bootctl_default_exec", 0o755, "shell")
for name in unused:
    block = re.search(rf"^(?:#pd-mapper\n)?service vendor\.{name} .*\n(?:[ \t]+.*\n)+", target, re.M)
    target = once(target, block[0], "")
add(vendor + "etc/init/hw/init.target.rc", target.encode(), config)
if args.kernel == "6.18":
    # FunctionFS needs linear buffers there, or adb does not answer.
    usb, count = re.subn(r"(?m)^(\s+mount functionfs \S+ /dev/\S+ \S+)$", r"\1,prefer_linear=1",
                         text("init/hw/init.qcom.usb.rc"))
    if count != 8:
        raise SystemExit("unexpected init.qcom.usb.rc")
    add(vendor + "etc/init/hw/init.qcom.usb.rc", usb.encode(), config)
debug = (root / "android/k66-debug.rc").read_text()
if args.kernel == "6.18":
    # The write guard closes the storage after an oops and restarts. A panic would lose the log.
    debug = once(debug, "panic_on_oops 1\n", "panic_on_oops 0\n")
add(vendor + "etc/init/k66-debug.rc", debug.encode(), config)
if args.adb_key:
    if args.data != "ram":
        raise SystemExit("--adb-key is only for the RAM variant")
    # Scripts on /vendor may not touch /data/misc; those on /product run as init itself.
    keys = "/data/misc/adb/adb_keys"
    add("overlay/product/etc/init/k66-adb.rc", f"""on post-fs-data
    write {keys} "{args.adb_key.read_text().split()[0]} k66-test"
    chown system shell {keys}
    chmod 0640 {keys}
    restorecon {keys}
""".encode(), "system_file")

# FastRPC: new device nodes, libraries and daemons
nodes = [(f"/dev/fastrpc-{d}{s}", "0644" if s else "0664", "vendor_xdsp_device" if s else "vendor_qdsp_device")
         for d in ("adsp", "cdsp", "sdsp") for s in ("", "-secure")]
add(vendor + "etc/ueventd.rc", (text("ueventd.rc").rstrip("\n") + "\n\n" + "".join(
    f"{n:<25} {m}   system     system\n" for n, m, _ in nodes)).encode(), config)
labels = "".join(f"{n} u:object_r:{t}:s0\n" for n, _, t in nodes)
if args.data == "ram":
    labels += "/dev/block/ram0 u:object_r:userdata_block_device:s0\n"
labels += "/dev/block/ram1 u:object_r:misc_block_device:s0\n"
if args.modem_ram:
    labels += "/dev/block/ram[2-5] u:object_r:vendor_modem_efs_partition_device:s0\n"
add(vendor + "etc/selinux/vendor_file_contexts",
    (text("selinux/vendor_file_contexts").rstrip("\n") + "\n" + labels).encode(), config)
for name in ("vendor.qti.adsprpc-guestos-service.rc", "vendor.qti.cdsprpc-service.rc"):
    add(vendor + "etc/init/" + name, (args.dsp / "etc/init" / name).read_bytes(), config)
# The ROM's HIDL DSP service only speaks to the 5.10 node.
add(vendor + "etc/init/vendor.qti.hardware.dsp@1.0-service.rc", b"# not used with kernel 6.6\n", config)
for name, label in (("adsprpcd", "vendor_adsprpcd_exec"), ("cdsprpcd", "vendor_cdsprpcd_exec"),
                    ("sscrpcd", "vendor_sensors_exec")):
    add(vendor + "bin/" + name, (args.dsp / "bin" / name).read_bytes(), label, 0o755, "shell")
for name, label in (("libadsprpc.so", "same_process_hal_file"), ("libcdsprpc.so", "same_process_hal_file"),
                    ("libsdsprpc.so", "same_process_hal_file"),
                    ("vendor.qti.hardware.dsp-V1-ndk.so", "same_process_hal_file"),
                    ("libadsp_default_listener.so", "vendor_file"), ("libcdsp_default_listener.so", "vendor_file"),
                    ("libssc_default_listener.so", "vendor_file")):
    data = (args.dsp / "lib64" / name).read_bytes()
    if name == "libcdsprpc.so":
        # Asking for an unsigned session while a signed one is open: 5.10 libraries refuse with
        # 14, which the ROM's libSnpeHtpV69Stub takes as "already set". The new library says 5,
        # and the camera provider crashes. str w20, [sp]; mov w21, #5 -> #14; bl; b
        old = bytes.fromhex("f40300b9b50080523fb00094c1ffff17")
        if data.count(old) != 1:
            raise SystemExit("libcdsprpc.so: unknown version")
        data = data.replace(old, old[:4] + bytes.fromhex("d5018052") + old[8:])
    add(vendor + "lib64/" + name, data, label)

for f in sorted(f for f in (args.extra.rglob("*") if args.extra else ()) if f.is_file()):
    name = f.relative_to(args.extra).as_posix()
    if vendor + name in meta or name.split("/")[0] not in ("bin", "etc"):
        raise SystemExit(f"--extra: {name} is not allowed")
    body = f.read_bytes().replace(b"\r\n", b"\n")
    if name.startswith("etc/"):
        add(vendor + name, body, config)
    else:
        add(vendor + name, body, "vendor_qti_init_shell_exec" if name == "bin/init.qti.kernel.sh" else "vendor_file",
            0o755, "shell")

# Directories, with the attributes the ROM gives them
for path in {str(Path(f).parents[i].as_posix()) for f in meta for i in range(len(Path(f).parents))} - {"."}:
    kind = (config if path.startswith(vendor + "etc") else
            "system_file" if path.startswith("overlay/product") else "vendor_file")
    meta[path] = ("root", "shell" if path.startswith("overlay/vendor") else "root",
                  0o751 if path in (vendor + "bin", vendor + "bin/hw") else 0o755, kind)
ids = {"root": 0, "shell": 2000}
(args.out / "fs_config").write_bytes((" 0 0 755\n" + "".join(  # first line: the root
    f"{k} {ids[o]} {ids[g]} {m:o}\n" for k, (o, g, m, _) in sorted(meta.items()))).encode())
(args.out / "file_contexts").write_bytes(("/(.*)? u:object_r:vendor_file:s0\n" + "".join(
    f"/{re.escape(k)} u:object_r:{l}:s0\n" for k, (_, _, _, l) in sorted(meta.items())
    if l != "vendor_file")).encode())
size = sum(f.stat().st_size for f in tree.rglob("*") if f.is_file())
print(f"{len(modules)} modules, {len(names)} loaded, /data: {args.data}, {size / 1e6:.1f} MB")
