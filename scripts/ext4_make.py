#!/usr/bin/env python3
"""Make a read-only ext4 image with owners, modes and SELinux labels, without any other tool.

Usage: ext4_make.py DIR IMAGE SIZE_MB   (DIR holds tree, fs_config and file_contexts)
Check the result with ext4_check.py, and with e2fsck where there is one.
"""
from pathlib import Path
import re
import struct
import sys
import uuid

BS, PER_GROUP, INODES, ISIZE = 4096, 32768, 2048, 256
TIME = 1230768000
src, out, blocks = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]) * 256
groups = -(-blocks // PER_GROUP)
table = INODES * ISIZE // BS
if groups * 32 > BS:
    raise SystemExit("image too large for one descriptor block")


def has_backup(g):
    return g < 2 or any(g == b ** e for b in (3, 5, 7) for e in range(1, 9))


img = bytearray(blocks * BS)
meta = [g * PER_GROUP + (2 if has_backup(g) else 0) for g in range(groups)]  # first bitmap block
free = [[m + 2 + table, min((g + 1) * PER_GROUP, blocks)] for g, m in enumerate(meta)]
if any(a >= b for a, b in free):
    raise SystemExit("last group too small, change SIZE_MB")

rules = [r.rsplit(" ", 1) for r in (src / "file_contexts").read_text().splitlines()]
label = lambda p: [c for r, c in rules if re.fullmatch(r, "/" + p)][-1]
nodes = {}
for line in (src / "fs_config").read_text().splitlines():
    path, uid, gid, mode = line.rsplit(" ", 3)
    nodes[path] = (int(uid), int(gid), int(mode, 8))
nodes["lost+found"] = (0, 0, 0o700)
real = {p.relative_to(src / "tree").as_posix() for p in (src / "tree").rglob("*")}
if real != nodes.keys() - {"", "lost+found"}:
    raise SystemExit(f"fs_config and tree differ: {sorted(real ^ nodes.keys())[:5]}")
folder = {p for p in nodes if p in ("", "lost+found") or (src / "tree" / p).is_dir()}
number = {"": 2, "lost+found": 11}
for n, p in enumerate((p for p in sorted(nodes) if p not in number), 12):
    number[p] = n
if len(nodes) + 11 > groups * INODES:
    raise SystemExit("too many files")
parent = lambda p: p.rpartition("/")[0]
children = {p: [c for c in sorted(nodes) if c and parent(c) == p] for p in folder}


def store(data):
    """Place data in free blocks; returns the extents."""
    runs, logical, left = [], 0, -(-len(data) // BS)
    while left:
        area = next((f for f in free if f[0] < f[1]), None)
        if not area:
            raise SystemExit("image too small")
        n = min(left, area[1] - area[0], PER_GROUP - 1)
        part = data[logical * BS:(logical + n) * BS]
        img[area[0] * BS:area[0] * BS + len(part)] = part
        runs.append((logical, n, area[0]))
        area[0] += n
        logical += n
        left -= n
    if len(runs) > 4:
        raise SystemExit("file in too many pieces")
    return runs


def listing(p):
    entries = [(number[p], ".", 2), (number[parent(p)], "..", 2)]
    entries += [(number[c], c.rpartition("/")[2], 2 if c in folder else 1) for c in children[p]]
    result, block = b"", []
    size = lambda name: (8 + len(name.encode()) + 3) & ~3

    def close():
        data = b""
        for i, (n, name, kind) in enumerate(block):
            step = size(name) if i < len(block) - 1 else BS - len(data)
            data += (struct.pack("<IHBB", n, step, len(name.encode()), kind) + name.encode()).ljust(step, b"\0")
        return data
    for e in entries:
        if sum(size(x[1]) for x in block) + size(e[1]) > BS:
            result, block = result + close(), []
        block.append(e)
    return result + close()


for p, (uid, gid, mode) in nodes.items():
    data = listing(p) if p in folder else (src / "tree" / p).read_bytes()
    runs = store(data)
    links = 2 + sum(c in folder for c in children[p]) if p in folder else 1
    node = bytearray(ISIZE)
    struct.pack_into("<2HI4I2H2I", node, 0, (0x4000 if p in folder else 0x8000) | mode, uid, len(data),
                     TIME, TIME, TIME, 0, gid, links, sum(r[1] for r in runs) * BS // 512, 0x80000)
    struct.pack_into("<4HI", node, 40, 0xF30A, len(runs), 4, 0, 0)
    for i, (logical, n, start) in enumerate(runs):
        struct.pack_into("<I2HI", node, 52 + 12 * i, logical, n, start >> 32, start & 0xFFFFFFFF)
    struct.pack_into("<H", node, 128, 32)
    value = label(p).encode() + b"\0"
    space = ISIZE - 128 - 32 - 4
    at = (space - len(value)) & ~3
    struct.pack_into("<I", node, 160, 0xEA020000)
    struct.pack_into("<BBHIII", node, 164, 7, 6, at, 0, len(value), 0)
    node[180:187] = b"selinux"
    node[164 + at:164 + at + len(value)] = value
    g, i = divmod(number[p] - 1, INODES)
    pos = (meta[g] + 2) * BS + i * ISIZE
    img[pos:pos + ISIZE] = node

used_inodes = max(number.values())
table_of_groups = b""
free_blocks = free_inodes = 0
for g in range(groups):
    start, end = g * PER_GROUP, min((g + 1) * PER_GROUP, blocks)
    bits = (1 << free[g][0] - start) - 1 | ((1 << PER_GROUP) - 1) ^ ((1 << end - start) - 1)
    img[meta[g] * BS:(meta[g] + 1) * BS] = bits.to_bytes(BS, "little")
    n = min(max(used_inodes - g * INODES, 0), INODES)
    bits = (1 << n) - 1 | ((1 << 8 * BS) - 1) ^ ((1 << INODES) - 1)
    img[(meta[g] + 1) * BS:(meta[g] + 2) * BS] = bits.to_bytes(BS, "little")
    fb, fi = end - free[g][0], INODES - n
    dirs = sum((number[p] - 1) // INODES == g for p in folder)
    table_of_groups += struct.pack("<3I4H", meta[g], meta[g] + 1, meta[g] + 2, fb, fi, dirs, 0).ljust(32, b"\0")
    free_blocks += fb
    free_inodes += fi
for g in filter(has_backup, range(groups)):
    sb = bytearray(1024)
    struct.pack_into("<13I", sb, 0, groups * INODES, blocks, 0, free_blocks, free_inodes, 0, 2, 2,
                     PER_GROUP, PER_GROUP, INODES, 0, TIME)
    struct.pack_into("<6H4I2H", sb, 52, 0, 0xFFFF, 0xEF53, 1, 1, 0, TIME, 0, 0, 1, 0, 0)
    struct.pack_into("<I2H3I", sb, 84, 11, ISIZE, g, 0x8, 0x2 | 0x40, 0x1 | 0x2 | 0x40)
    sb[104:120] = uuid.uuid5(uuid.NAMESPACE_URL, "marble-k66").bytes
    sb[120:123] = b"k66"
    struct.pack_into("<2H", sb, 348, 32, 32)
    base = g * PER_GROUP * BS
    img[base + (1024 if not g else 0):base + (1024 if not g else 0) + 1024] = sb
    img[base + BS:base + BS + len(table_of_groups)] = table_of_groups
out.write_bytes(img)
print(f"{out.name}: {len(nodes)} entries, {free_blocks * BS / 1e6:.0f} MB free")
