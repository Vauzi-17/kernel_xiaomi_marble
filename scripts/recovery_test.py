#!/usr/bin/env python3
"""Put a recovery ramdisk behind a test kernel, without any access to user data.

The recovery's own files stay as they are. A second archive, unpacked after the first one,
replaces its mount tables, drops the decryption triggers and adds the guard from mini/.

Usage: recovery_test.py [--log|--ram-log] [--guard=trial|--guard=data|--rescue] ROM_BOOT RECOVERY IMAGE MINI_BOOT EXTRA_KO_DIR OUT [KEY_TOOLS [KEY_LIST]]
  ROM_BOOT   header to keep (OS version and patch level must match the installed Android)
  MINI_BOOT  image from mini/build.sh, for its init program. With "-" the recovery starts
             directly and with its own USB setup, for a kernel that is known to work.
  KEY_TOOLS  directory with rpmb-counter: adds mini/key-test.sh and a librpmb.so that cannot write.
             The recovery program itself is not started then.
  KEY_LIST   "sha256 name" of the files in /metadata/vold/metadata_encryption/key. With it the
             recovery does start and opens the real /data, mounted read-only, after mini/data-gate.sh
             found the kernel's write guard and exactly these files.
  --guard    write guard of the 6.18 kernel: "ro" (default), "trial" to open recovery_b, or, only with a
             KEY_LIST, "data": userdata stays closed until "open" is written to /proc/marble_guard.
  --log      the 6.18 kernel saves its log to the oops partition every three seconds, and
             every restart, a crash included, ends in fastboot.
  --ram-log  the same, and every kernel message also goes to the RAM log (ramoops) at once.
  --rescue   for the installed 6.6 kernel: neither the recovery program nor any key service, but
             the device nodes of userdata and metadata and map-restore from the directory EXTRA_KO_DIR.
"""
from pathlib import Path
import hashlib
import re
import runpy
import struct
import sys

root = Path(__file__).resolve().parents[1]
options = [x for x in sys.argv if x.startswith("--") and x not in ("--log", "--ram-log")]
log = b" marble_guard_log=3 nmi_watchdog=nopanic qcom_reboot_reason.always_fastboot=1" if "--log" in sys.argv or "--ram-log" in sys.argv else b""
log += b" ignore_loglevel" if "--ram-log" in sys.argv else b""
sys.argv = [x for x in sys.argv if not x.startswith("--")]
if not set(options) <= {"--guard=trial", "--guard=data", "--guard=ro", "--rescue"} or len(options) > 1:
    raise SystemExit(__doc__)
rescue = options == ["--rescue"]
mode = options[0][8:] if options and not rescue else "ro"
rom, recovery, kernel, mini, extra, out = (Path(x) for x in sys.argv[1:7])
keys = Path(sys.argv[7]) if len(sys.argv) > 7 else None
data = Path(sys.argv[8]).read_text() if len(sys.argv) > 8 else ""
if (mode == "data") != bool(data and options) or (options and keys and mode != "data") or (rescue and str(mini) != "-"):
    raise SystemExit("these options do not go together")
if data and (len(data.splitlines()) != 4 or not re.fullmatch(r"(?:[0-9a-f]{64} [a-z_]+\n){4}", data)):
    raise SystemExit("KEY_LIST does not name the four files of the key")
sys.argv = ["vboot_tool.py"]
tool = runpy.run_path(str(root / "scripts/vboot_tool.py"), run_name="library")
PRIVATE = r"userdata|metadata|misc|persist|/frp|by-name/frp|rescue|/data|modemst|\bfsg\b|\bfsc\b|/efs"


def ramdisk(path):
    data = path.read_bytes()
    size, length = struct.unpack_from("<2I", data, 8)
    start = 4096 + len(tool["pad"](data[4096:4096 + size], 4096))
    return data[start:start + length]


old = ramdisk(recovery)
files = tool["cpio_read"](tool["lz4_unpack"](old))
text = lambda name: files[name][1].decode()
code = lambda body: "\n".join(x for x in body.split("\n") if not x.lstrip().startswith("#"))

# No ROM partition either: the recovery takes /data from the fstab it finds on /vendor.
# The recovery crashes at start when it knows no /data at all, so it gets one on a device that
# does not exist.
NO_DATA = "/dev/block/by-name/nodata /data ext4 ro defaults\n"
fstab = ("# Test image: nothing to mount.\n"
         "/dev/block/bootdevice/by-name/boot /boot emmc defaults slotselect\n" + NO_DATA)
if data:
    # The two lines as the recovery has them, but read-only, without the journals and without
    # everything that checks, formats or enlarges.
    NO_DATA = ("/dev/block/by-name/metadata /metadata ext4 ro,noload,noatime,nosuid,nodev wait\n"
               "/dev/block/bootdevice/by-name/userdata /data f2fs "
               "ro,norecovery,noatime,nosuid,nodev,inlinecrypt latemount,wait,"
               "fileencryption=aes-256-xts:aes-256-cts:v2+inlinecrypt_optimized+wrappedkey_v0,"
               "keydirectory=/metadata/vold/metadata_encryption,"
               "metadata_encryption=aes-256-xts:wrappedkey_v0\n")
    # The recovery takes /metadata and /data for the decryption from this file.
    decryption = NO_DATA
    # A copy in memory, made by mini/recovery-guard.sh.
    NO_DATA += "/misc.img /misc emmc defaults defaults\n"
    fstab = fstab.replace("/dev/block/by-name/nodata /data ext4 ro defaults\n", NO_DATA)
    for part in ("aes-256-xts:aes-256-cts:v2+inlinecrypt_optimized+wrappedkey_v0", "=aes-256-xts:wrappedkey_v0"):
        if part not in text("system/etc/recovery.fstab"):
            raise SystemExit("the recovery describes the encryption differently")
flags = "\n".join(x for x in text("system/etc/twrp.flags").split("\n")
                  if x.startswith("#") or not re.search(PRIVATE + "|mapper|^/mi_ext", x))
rc = text("init.recovery.qcom.rc")
if rc.count("on fs\n") != 1:
    raise SystemExit("unexpected init.recovery.qcom.rc")
rc = rc.replace("on fs\n", """on fs
    exec u:r:recovery:s0 root root -- /system/bin/sh /guard.sh
""") + """
service test-log /init stream /dev/block/by-name/oops
    user root
    disabled
    oneshot
    seclabel u:r:recovery:s0

service test-report /system/bin/sh /report.sh
    user root
    disabled
    oneshot
    seclabel u:r:recovery:s0

on boot
    start test-log
    start test-report
"""
if data:
    rc += """
service data-notes /system/bin/sh /data-notes.sh
    user root
    disabled
    oneshot
    seclabel u:r:recovery:s0
"""
# On 6.18 the USB port must not be switched off and on again, and FunctionFS needs linear buffers
# (both from the port's own recovery).
usb = text("init.recovery.usb.rc")
node = "/sys/bus/platform/devices/${ro.boot.usb.dwc3_msm:-a600000.ssusb}/mode"
bounce = f"    write {node} idle\n    wait /sys/class/udc/${{ro.boot.usbcontroller}} 0\n"
if usb.count(bounce) != 1 or usb.count(",no_disconnect=1\n") != 3:
    raise SystemExit("unexpected init.recovery.usb.rc")
usb = usb.replace(bounce, "").replace(",no_disconnect=1\n", ",no_disconnect=1,prefer_linear=1\n")


def untriggered(name, trigger):
    """The same file with its services, but without the blocks that start them."""
    return re.sub(rf"(?m)^on {trigger}.*\n(?:[ \t]+.*\n)*", "", text(name))


security = {name: untriggered(name, trigger) for name, trigger in (
    ("init.recovery.qcom_decrypt.rc", "property:"),
    ("init.recovery.qcom_decrypt.fbe.rc", "property:"),
    ("vendor/etc/init/android.hardware.security.keymint-service-qti.rc", "property:"),
    ("system/etc/init/keystore2.rc", "late-init"))}
new = {"system/etc/recovery.fstab": fstab, "system/etc/twrp.flags": flags, "init.recovery.qcom.rc": rc,
       "init.recovery.usb.rc": usb} | security
for name in ("system/etc/recovery.fstab", "system/etc/twrp.flags"):
    if re.search(PRIVATE + "|formattable", code(new[name].replace(NO_DATA, ""))):
        raise SystemExit(f"{name} still refers to user data")
if any(re.search(r"(?m)^\s*(start|class_start|install_keyring)\b", body) for body in security.values()):
    raise SystemExit("a decryption trigger is left")
if data:
    # Here they have to stay, all but the ones for gatekeeper.
    security = {name: text(name) for name in security}
    name = "init.recovery.qcom_decrypt.fbe.rc"
    security[name], count = re.subn(r"(?m)^on property:vendor\.sys\.listeners\.registered=true\n"
                                    r"\s+start gatekeeper-1-0-qti\n|^\s+stop gatekeeper-1-0-qti\n", "", security[name])
    if count != 2:
        raise SystemExit(f"unexpected {name}")
    new |= security
add = {name: (files[name][0], body.encode()) for name, body in new.items()}
add |= {"guard.sh": (0o100755, (root / "mini/recovery-guard.sh").read_bytes()),
        "report.sh": (0o100755, (root / "mini/recovery-report.sh").read_bytes())}
if str(mini) == "-":
    add["init.recovery.usb.rc"] = files["init.recovery.usb.rc"]
    add["init.recovery.qcom.rc"] = (add["init.recovery.qcom.rc"][0], rc.replace("    start test-log\n", "").encode())
else:
    boot = tool["cpio_read"](tool["lz4_unpack"](ramdisk(mini)))
    add |= {"init": (0o100750, boot["init"][1]), "init.android": files["init"], "extra": (0o40755, b"")}
    add |= {f"extra/{n}": (0o100644, (extra / n).read_bytes()) for n in ("block2mtd.ko", "mtdoops.ko")}


def without_program():
    service = text("init.recovery.service.rc")
    if service.count("service recovery /system/bin/recovery\n") != 1:
        raise SystemExit("unexpected init.recovery.service.rc")
    return files["init.recovery.service.rc"][0], service.replace(
        "service recovery /system/bin/recovery\n",
        "service recovery /system/bin/recovery\n    disabled\n").encode()


if rescue:
    add |= {"rescue": (0o100644, b""), "init.recovery.service.rc": without_program(),
            "map-restore": (0o100755, (extra / "map-restore").read_bytes()),
            "first_stage_ramdisk/fstab.qcom": (0o100644, b"# Rescue image: nothing to mount.\n")}
if keys:
    # The real versions, so that the security chip sees the same ones as with the installed Android.
    # Header: 7 bits each for a.b.c, then years since 2000 (7 bits) and month (4 bits).
    version = struct.unpack_from("<I", rom.read_bytes(), 16)[0]
    release, patch = version >> 25, f"{2000 + (version >> 4 & 127)}-{version & 15:02}-01"
    props = text("prop.default")
    for name, value in (("ro.build.version.release", release), ("ro.build.version.security_patch", patch),
                        ("ro.vendor.build.security_patch", patch)):
        props, count = re.subn(rf"(?m)^{re.escape(name)}=.*$", f"{name}={value}", props)
        if count != 1:
            raise SystemExit(f"{name} not found once")
    # The test stops the recovery program anyway. Without it nothing takes over the screen from the
    # bootloader, which sometimes makes the display driver panic on 6.18.
    library = "vendor/lib64/librpmb.so"
    locked = runpy.run_path(str(root / "scripts/rpmb_readonly.py"), run_name="library")["patch"](files[library][1])
    # Gatekeeper can clear the record of the PIN, so its service is not in this image. The client
    # libraries stay, the recovery program is linked against them.
    for name in ("system/bin/android.hardware.gatekeeper@1.0-service-qti",
                 "vendor/lib64/hw/android.hardware.gatekeeper@1.0-impl-qti.so"):
        if name not in files:
            raise SystemExit(f"{name} not found")
        add[name] = (0o100644, b"")
    body = security["init.recovery.qcom_decrypt.fbe.rc"]
    body = re.sub(rf"(?m)^service (?:gatekeeper{'' if data else '|keystore'}).*\n(?:[ \t]+.*\n)*", "", body)
    if "gatekeeper" in code(body):
        raise SystemExit("gatekeeper is left")
    add |= {"prop.default": (files["prop.default"][0], props.encode()),
            "init.recovery.service.rc": without_program(),
            library: (files[library][0], locked),
            "init.recovery.qcom_decrypt.fbe.rc": (files["init.recovery.qcom_decrypt.fbe.rc"][0], body.encode()),
            "first_stage_ramdisk/fstab.qcom": (0o100644, b"# Test image: nothing to mount.\n"),
            "key-test.sh": (0o100755, (root / "mini/key-test.sh").read_bytes()),
            "key-test.sha": (0o100644, hashlib.sha256(locked).hexdigest().encode() + b"\n"),
            "rpmb-counter": (0o100755, (keys / "rpmb-counter").read_bytes())}
if data:
    script = "system/bin/prepdecrypt.sh"
    for name in ("init.recovery.service.rc", "key-test.sh", "key-test.sha"):
        del add[name]
    add |= {script: (files[script][0], (root / "mini/data-gate.sh").read_bytes()),
            "system/bin/prepdecrypt.real.sh": files[script],
            "system/etc/fstab.default": (0o100644, decryption.encode()),
            "data-notes.sh": (0o100755, (root / "mini/data-notes.sh").read_bytes()),
            "data-test.sha": (0o100644, data.encode()),
            "data-test.rpmb": (0o100644, hashlib.sha256(locked).hexdigest().encode() + b"\n")}
full = old + tool["lz4_pack"](tool["cpio_write"](add))

image, head = kernel.read_bytes(), bytearray(rom.read_bytes()[:4096])
if head[:8] != b"ANDROID!" or image[56:60] != b"ARMd":
    raise SystemExit("wrong input file")
struct.pack_into("<2I", head, 8, len(image), len(full))
# The last two only mean something to 6.18: close the boot splash early and refuse storage writes.
struct.pack_into("<1536s", head, 44, b"panic=5 qcom_dload_mode.download_mode=0 "
                 b"msm_drm.marble_no_splash=1 marble_guard=" + mode.encode() + log)
struct.pack_into("<I", head, 1580, 0)
out.write_bytes(bytes(head) + tool["pad"](image, 4096) + tool["pad"](full, 4096))
print(f"{out}: {len(files)} recovery files, {len(add)} replaced or added, ramdisk {len(full)}")
