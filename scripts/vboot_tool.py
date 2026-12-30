#!/usr/bin/env python3
"""Assemble a kernel 6.6 or 6.18 vendor_boot (header v4) from the ROM's own vendor_boot.

The ROM's platform ramdisk and bootconfig are kept byte for byte. Only the "dlkm"
ramdisk (modules), the DTB and the command line are replaced.

Usage: vboot_tool.py info IMAGE
       vboot_tool.py unpack IMAGE DIR
       vboot_tool.py build ROM_IMAGE MODULE_DIR UKEE.dtb OUT [--fstab FILE] [--size BYTES] [--lists DIR]
       vboot_tool.py selftest ROM_IMAGE
       vboot_tool.py boot ROM_BOOT IMAGE OUT [--ramdisk DIR | --add DIR] [--cmdline TEXT]
"""
import argparse
from pathlib import Path
import re
import struct
import sys

import lz4.block

LISTS = Path(__file__).resolve().parents[1] / "boot-6.6"
# LineageOS 6.6 command line for this platform.
CMDLINE = "disable_dma32=on log_buf_len=1M printk.devkmsg=on scsi_mod.scan=sync bootconfig"
LZ4_MAGIC = 0x184C2102
LZ4_CHUNK = 8 << 20
HEADER = struct.Struct("<8s5I2048sI16s2IQ4I")
ENTRY = struct.Struct("<3I32s16I")


def pad(data, page):
    return data + b"\0" * (-len(data) % page)


def lz4_unpack(data):
    if struct.unpack_from("<I", data)[0] != LZ4_MAGIC:
        raise ValueError("ramdisk is not legacy LZ4")
    out, pos = [], 4
    while pos + 4 <= len(data):
        size, = struct.unpack_from("<I", data, pos)
        pos += 4
        if size == LZ4_MAGIC:
            continue
        if not size:
            break
        out.append(lz4.block.decompress(data[pos:pos + size], uncompressed_size=LZ4_CHUNK))
        pos += size
    return b"".join(out)


def lz4_pack(data):
    out = [struct.pack("<I", LZ4_MAGIC)]
    for pos in range(0, len(data), LZ4_CHUNK):
        block = lz4.block.compress(data[pos:pos + LZ4_CHUNK], mode="high_compression",
                                   compression=12, store_size=False)
        out += [struct.pack("<I", len(block)), block]
    return b"".join(out)


def cpio_read(data):
    pos, files = 0, {}
    while True:
        if data[pos:pos + 6] != b"070701":
            raise ValueError("bad cpio header")
        f = [int(data[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
        name = data[pos + 110:pos + 109 + f[11]].decode()
        body = (pos + 110 + f[11] + 3) & ~3
        if name == "TRAILER!!!":
            return files
        files[name] = (f[1], data[body:body + f[6]])
        pos = (body + f[6] + 3) & ~3


def cpio_write(files):
    out = bytearray()
    items = [(n, *files[n]) for n in sorted(files)] + [("TRAILER!!!", 0, b"")]
    for ino, (name, mode, body) in enumerate(items, 300000):
        raw = name.encode() + b"\0"
        links = 1
        fields = (ino, mode, 0, 0, links, 0, len(body), 0, 0, 0, 0, len(raw), 0)
        out += b"070701" + b"".join(b"%08X" % v for v in fields) + raw
        out += b"\0" * (-len(out) % 4) + body
        out += b"\0" * (-len(out) % 4)
    return pad(bytes(out), 256)


class VendorBoot:
    def __init__(self, data):
        (magic, version, self.page, self.kernel_addr, self.ramdisk_addr, ramdisk_size, cmdline,
         self.tags_addr, self.name, header_size, dtb_size, self.dtb_addr,
         table_size, count, entry_size, config_size) = HEADER.unpack_from(data)
        if magic != b"VNDRBOOT" or version != 4 or entry_size != ENTRY.size:
            raise ValueError("not a v4 vendor_boot image")
        self.cmdline = cmdline.rstrip(b"\0").decode()
        up = lambda n: (n + self.page - 1) // self.page * self.page
        ramdisk = up(header_size)
        dtb = ramdisk + up(ramdisk_size)
        table = dtb + up(dtb_size)
        config = table + up(table_size)
        self.dtb = data[dtb:dtb + dtb_size]
        self.bootconfig = data[config:config + config_size]
        self.ramdisks = []
        for i in range(count):
            size, offset, kind, name, *board = ENTRY.unpack_from(data, table + i * ENTRY.size)
            self.ramdisks.append([kind, name.rstrip(b"\0"), board, data[ramdisk + offset:ramdisk + offset + size]])

    def pack(self):
        blob, table = b"", b""
        for kind, name, board, data in self.ramdisks:
            table += ENTRY.pack(len(data), len(blob), kind, name, *board)
            blob += data
        cmdline = self.cmdline.encode()
        if len(cmdline) >= 2048:
            raise ValueError("command line too long")
        head = HEADER.pack(b"VNDRBOOT", 4, self.page, self.kernel_addr, self.ramdisk_addr, len(blob),
                           cmdline, self.tags_addr, self.name, HEADER.size, len(self.dtb), self.dtb_addr,
                           len(table), len(self.ramdisks), ENTRY.size, len(self.bootconfig))
        return b"".join(pad(x, self.page) for x in (head, blob, self.dtb, table, self.bootconfig))


def modinfo(data):
    info = {}
    for key, value in re.findall(rb"(?<=\0)(depends|softdep|alias|name)=([^\0]*)(?=\0)", b"\0" + data):
        info.setdefault(key.decode(), []).append(value.decode())
    return info


def module_index(modules):
    """Build modules.dep, .alias and .softdep for {file name: content}."""
    key = lambda n: n.removesuffix(".ko").replace("-", "_")
    by_key = {key(n): n for n in modules}
    info = {n: modinfo(d) for n, d in modules.items()}
    direct = {}
    for name in modules:
        wanted = [d for d in ",".join(info[name].get("depends", [])).split(",") if d]
        missing = [d for d in wanted if key(d) not in by_key]
        if missing:
            raise ValueError(f"{name} needs {missing}, not in this set")
        direct[name] = [by_key[key(d)] for d in wanted]

    def order(name):
        """Dependencies, each before everything it depends on (init loads from the end)."""
        done, result = set(), []

        def visit(mod, chain):
            if mod in chain:
                raise ValueError(f"dependency loop at {mod}")
            if mod not in done:
                for dep in direct[mod]:
                    visit(dep, chain | {mod})
                done.add(mod)
                result.append(mod)
        visit(name, frozenset())
        return result[-2::-1]

    dep = "".join(f"/lib/modules/{n}:{''.join(' /lib/modules/' + d for d in order(n))}\n" for n in sorted(modules))
    # init inserts the list from its end without recursing, so check that order holds.
    for name in modules:
        loaded = set()
        for mod in reversed(order(name)):
            if not loaded.issuperset(direct[mod]):
                raise ValueError(f"bad load order for {name} at {mod}")
            loaded.add(mod)
    alias = "".join(f"alias {a} {key(n)}\n" for n in sorted(modules) for a in info[n].get("alias", []))
    soft = "".join(f"softdep {key(n)} {s}\n" for n in sorted(modules) for s in info[n].get("softdep", []))
    return dep, alias, soft


def build(args):
    boot = VendorBoot(Path(args.rom).read_bytes())
    found = {p.name: p for p in Path(args.modules).rglob("*.ko")}
    read = lambda name: [x for x in (args.lists / name).read_text().split("\n") if x and not x.startswith("#")]
    first, recovery = read("modules.load.vendor_boot"), read("modules.load.recovery")
    wanted = sorted({Path(x).name for x in first + recovery})
    absent = [x for x in wanted if x not in found]
    if absent:
        raise ValueError(f"modules not built: {absent}")
    modules = {n: found[n].read_bytes() for n in wanted}
    dep, alias, soft = module_index(modules)
    base = "lib/modules/"
    files = {"lib": (0o40755, b""), "lib/modules": (0o40755, b"")}
    files |= {base + n: (0o100644, d) for n, d in modules.items()}
    lines = lambda x: ("\n".join(Path(i).name for i in x) + "\n").encode()
    for name, body in (("modules.load", lines(first)), ("modules.load.recovery", lines(recovery)),
                       ("modules.dep", dep.encode()), ("modules.alias", alias.encode()),
                       ("modules.softdep", soft.encode()),
                       ("modules.blocklist", (args.lists / "modules.blocklist").read_bytes())):
        files[base + name] = (0o100644, body)
    if args.fstab:
        files["first_stage_ramdisk"] = (0o40755, b"")
        files["first_stage_ramdisk/fstab.qcom"] = (0o100644, Path(args.fstab).read_bytes())
    slot = next(r for r in boot.ramdisks if r[1] == b"dlkm")
    slot[3] = lz4_pack(cpio_write(files))
    boot.dtb = Path(args.dtb).read_bytes()
    boot.cmdline = CMDLINE
    image = boot.pack()
    if len(image) > args.size:
        raise ValueError(f"image is {len(image)} bytes, partition is {args.size}")
    Path(args.out).write_bytes(image + b"\0" * (args.size - len(image)))
    print(f"{args.out}: {len(modules)} modules, {len(first)} loaded early, {len(image)} of {args.size} bytes used")


def info(args):
    boot = VendorBoot(Path(args.image).read_bytes())
    print("cmdline:", boot.cmdline)
    print("bootconfig:", boot.bootconfig.decode().split("\n"))
    print("dtb:", len(boot.dtb), "bytes")
    for kind, name, _, data in boot.ramdisks:
        files = cpio_read(lz4_unpack(data))
        print(f"ramdisk type {kind} {name.decode()!r}: {len(data)} bytes, {len(files)} entries, "
              f"{sum(n.endswith('.ko') for n in files)} modules")


def unpack(args):
    boot = VendorBoot(Path(args.image).read_bytes())
    for _, name, _, data in boot.ramdisks:
        for path, (mode, body) in cpio_read(lz4_unpack(data)).items():
            target = Path(args.dir) / (name.decode() or "platform") / path
            if mode >> 12 == 4:
                target.mkdir(parents=True, exist_ok=True)
            elif mode >> 12 == 8:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)


def selftest(args):
    """Prove the parsers and the dependency index on the ROM's own image."""
    data = Path(args.image).read_bytes()
    boot = VendorBoot(data)
    image = boot.pack()
    print("repack identical:", data.startswith(image))
    files = cpio_read(lz4_unpack(next(r for r in boot.ramdisks if r[1] == b"dlkm")[3]))
    again = cpio_read(lz4_unpack(lz4_pack(cpio_write(files))))
    print("cpio and lz4 round trip:", again == files)
    parse = lambda text: {Path(l.split(":")[0]).name: [Path(x).name for x in l.split(":")[1].split()]
                          for l in text.splitlines()}
    rom = parse(files["lib/modules/modules.dep"][1].decode())
    ours = parse(module_index({Path(n).name: b for n, (_, b) in files.items() if n.endswith(".ko")})[0])
    same = sum(set(rom[n]) == set(ours.get(n, ())) for n in rom)
    print(f"modules.dep: {same} of {len(rom)} dependency sets equal")
    print("modules the ROM left out of its own index:", sorted(ours.keys() - rom.keys()) or "none")
    ok = data.startswith(image) and again == files and rom.keys() <= ours.keys() and same == len(rom)
    sys.exit(not ok)


def boot(args):
    """Swap the kernel of a v4 boot image, keeping its ramdisk and OS version fields.

    The OS version and patch level must not change: KeyMint would upgrade the keys that
    protect /data, and the ROM kernel could then no longer open it.
    """
    rom, kernel = Path(args.rom).read_bytes(), Path(args.kernel).read_bytes()
    size, ramdisk_size, _, header_size = struct.unpack_from("<4I", rom, 8)
    if rom[:8] != b"ANDROID!" or struct.unpack_from("<I", rom, 40)[0] != 4 or header_size != 1584:
        raise ValueError("not a v4 boot image")
    if kernel[56:60] != b"ARMd":
        raise ValueError("not an arm64 Image")
    start = 4096 + len(pad(rom[4096:4096 + size], 4096))
    ramdisk = rom[start:start + ramdisk_size]
    if args.ramdisk:
        files = {}
        for path in sorted(Path(args.ramdisk).rglob("*")):
            name = path.relative_to(args.ramdisk).as_posix()
            files[name] = (0o40755, b"") if path.is_dir() else (0o100755, path.read_bytes())
        ramdisk = lz4_pack(cpio_write(files))
    if args.add:
        files = cpio_read(lz4_unpack(ramdisk))
        for path in sorted(Path(args.add).rglob("*")):
            name = path.relative_to(args.add).as_posix()
            if name == "init" and "init.android" not in files:  # ours runs first and starts the ROM's
                files["init.android"] = files["init"]
            files[name] = (0o40755, b"") if path.is_dir() else (0o100755 if name == "init" else 0o100644,
                                                                path.read_bytes())
        ramdisk = lz4_pack(cpio_write(files))
    head = bytearray(rom[:4096])
    struct.pack_into("<2I", head, 8, len(kernel), len(ramdisk))
    if args.cmdline is not None:
        struct.pack_into("<1536s", head, 44, args.cmdline.encode())
    struct.pack_into("<I", head, 1580, 0)  # no boot signature
    Path(args.out).write_bytes(bytes(head) + pad(kernel, 4096) + pad(ramdisk, 4096))
    print(f"{args.out}: kernel {len(kernel)} (in memory {struct.unpack_from('<Q', kernel, 16)[0]}), "
          f"ramdisk {len(ramdisk)}, os field {struct.unpack_from('<I', head, 16)[0]:#x}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("info"); p.add_argument("image"); p.set_defaults(run=info)
    p = sub.add_parser("unpack"); p.add_argument("image"); p.add_argument("dir"); p.set_defaults(run=unpack)
    p = sub.add_parser("selftest"); p.add_argument("image"); p.set_defaults(run=selftest)
    p = sub.add_parser("boot"); p.add_argument("rom"); p.add_argument("kernel"); p.add_argument("out")
    p.add_argument("--ramdisk"); p.add_argument("--add"); p.add_argument("--cmdline"); p.set_defaults(run=boot)
    p = sub.add_parser("build")
    for name in ("rom", "modules", "dtb", "out"):
        p.add_argument(name)
    p.add_argument("--fstab")
    p.add_argument("--lists", type=Path, default=LISTS)
    p.add_argument("--size", type=int, default=100663296)
    p.set_defaults(run=build)
    args = parser.parse_args()
    args.run(args)
