#!/usr/bin/env python3
"""Compare an ext4 image with the tree, fs_config and file_contexts it was made from.

Usage: ext4_check.py [--label] IMAGE DIR
--label first writes the owners, modes and labels from the two lists into the image, and
updates files whose new content still fits their blocks.
"""
from pathlib import Path
import re
import struct
import sys

relabel = sys.argv[1] == "--label"
image, src = (Path(x) for x in sys.argv[1 + relabel:])
img = bytearray(image.read_bytes())
sb = img[1024:2048]
u16 = lambda b, o: struct.unpack_from("<H", b, o)[0]
u32 = lambda b, o: struct.unpack_from("<I", b, o)[0]
bs = 1024 << u32(sb, 24)
per_group, isize = u32(sb, 40), u16(sb, 88)
desc = u16(sb, 254) if u32(sb, 96) & 0x80 else 32


def position(n):
    group, index = divmod(n - 1, per_group)
    d = bs * (u32(sb, 20) + 1) + group * desc
    table = u32(img, d + 8) | (u32(img, d + 40) << 32 if desc >= 64 else 0)
    return table * bs + index * isize


def inode(n):
    pos = position(n)
    return bytes(img[pos:pos + isize])


def set_attributes(n, uid, gid, mode, text):
    """Set owner and mode, and store the label in the inode as its only extended attribute."""
    assert not u32(sb, 100) & 0x400, "metadata checksums are not supported"
    pos, ino = position(n), inode(n)
    struct.pack_into("<2H", img, pos, u16(ino, 0) & 0xF000 | mode, uid)
    struct.pack_into("<H", img, pos + 24, gid)
    assert not u32(ino, 104), "attributes in a separate block"
    first = 128 + u16(ino, 128) + 4
    value = text.encode() + b"\0"
    space = isize - first
    at = (space - len(value)) & ~3
    entry = struct.pack("<BBHIII", 7, 6, at, 0, len(value), 0) + b"selinux\0"
    assert len(entry) + 4 <= at, "label too long"
    body = entry.ljust(at, b"\0") + value.ljust(space - at, b"\0")
    img[pos + first - 4:pos + isize] = struct.pack("<I", 0xEA020000) + body


def extents(node):
    magic, count, _, depth = struct.unpack_from("<4H", node)
    assert magic == 0xF30A, "only extent-mapped files are supported"
    for i in range(count):
        e = 12 + 12 * i
        if depth:
            block = u32(node, e + 4) | u16(node, e + 8) << 32
            yield from extents(img[block * bs:(block + 1) * bs])
        else:
            yield u32(node, e), u16(node, e + 4), u32(node, e + 8) | u16(node, e + 6) << 32


def content(ino):
    size = u32(ino, 4)
    out = bytearray(size + bs)
    for logical, length, start in extents(ino[40:100]):
        out[logical * bs:(logical + length) * bs] = img[start * bs:(start + length) * bs]
    return bytes(out[:size])


def replace(n, body):
    ino = inode(n)
    runs = list(extents(ino[40:100]))
    if len(body) > sum(r[1] for r in runs) * bs:
        return
    for logical, length, start in runs:
        part = body[logical * bs:(logical + length) * bs]
        img[start * bs:(start + length) * bs] = part.ljust(length * bs, b"\0")
    struct.pack_into("<I", img, position(n) + 4, len(body))


def label(ino):
    areas = []
    extra = 128 + u16(ino, 128)
    if u32(ino, extra) == 0xEA020000:
        areas.append((ino, extra + 4, extra + 4))
    block = u32(ino, 104)
    if block:
        areas.append((img[block * bs:(block + 1) * bs], 32, 0))
    for data, pos, base in areas:
        while u32(data, pos):
            length, kind = data[pos], data[pos + 1]
            if kind == 6 and data[pos + 16:pos + 16 + length] == b"selinux":
                at = base + u16(data, pos + 2)
                return data[at:at + u32(data, pos + 8)].rstrip(b"\0").decode()
            pos += (16 + length + 3) & ~3
    return None


found = {}


def walk(n, path):
    ino = inode(n)
    found[path] = (u16(ino, 0), u16(ino, 2), u16(ino, 24), label(ino), ino, n)
    if u16(ino, 0) >> 12 != 4:
        return
    data, pos = content(ino), 0
    while pos < len(data):
        child, step, length = u32(data, pos), u16(data, pos + 4), data[pos + 6]
        name = data[pos + 8:pos + 8 + length].decode()
        if child and name not in (".", "..", "lost+found"):
            walk(child, f"{path}/{name}".lstrip("/"))
        pos += step


rules = [line.rsplit(" ", 1) for line in (src / "file_contexts").read_text().splitlines()]
walk(2, "")
config = [line.rsplit(" ", 3) for line in (src / "fs_config").read_text().splitlines()]
if relabel:
    for path, uid, gid, mode in config:
        want = [c for r, c in rules if re.fullmatch(r, "/" + path)][-1]
        set_attributes(found[path][5], int(uid), int(gid), int(mode, 8), want)
        source = src / "tree" / path
        if source.is_file() and content(found[path][4]) != source.read_bytes():
            replace(found[path][5], source.read_bytes())
    image.write_bytes(img)
    walk(2, "")
errors, seen = [], set()
for path, uid, gid, mode in config:
    seen.add(path)
    if path not in found:
        errors.append(f"missing {path}")
        continue
    got = found[path]
    want = [c for r, c in rules if re.fullmatch(r, "/" + path)][-1]
    if (got[0] & 0o7777, got[1], got[2], got[3]) != (int(mode, 8), int(uid), int(gid), want):
        errors.append(f"{path}: {got[0] & 0o7777:o} {got[1:4]}, expected {mode} {uid} {gid} {want}")
    if got[0] >> 12 == 8 and content(got[4]) != (src / "tree" / path).read_bytes():
        errors.append(f"{path}: content differs")
errors += [f"unexpected {p}" for p in found.keys() - seen]
print("\n".join(errors[:10]) or f"{len(found)} entries: content, owner, mode and label match")
sys.exit(bool(errors))
