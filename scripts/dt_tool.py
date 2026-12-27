#!/usr/bin/env python3
"""Pack a DTBO image, or check that a base DTB and overlay match the phone.

Usage: dt_tool.py pack OVERLAY.dtbo OUT.img
       dt_tool.py check BASE.dtb OVERLAY.dtbo
"""
import struct
import sys

# Read from the running phone (DTB index 7, DTBO index 32 of the ROM images).
BASE = {"qcom,msm-id": (0x24F, 0x10000), "qcom,board-id": (0, 0)}
OVERLAY = {"qcom,msm-id": (0x24F, 0x10000), "qcom,board-id": (0x10008, 0), "xiaomi,miboard-id": (0xF, 0)}


def root_props(data):
    if data[:4] != b"\xd0\x0d\xfe\xed":
        raise ValueError("not a flattened device tree")
    pos, strings = struct.unpack_from(">2I", data, 8)
    props, depth = {}, 0
    while True:
        token, = struct.unpack_from(">I", data, pos)
        pos += 4
        if token == 1:
            pos = (data.index(b"\0", pos) + 4) & ~3
            depth += 1
            if depth > 1:
                return props
        elif token == 3:
            size, name = struct.unpack_from(">2I", data, pos)
            pos += 8
            key = data[strings + name:data.index(b"\0", strings + name)].decode()
            props[key] = data[pos:pos + size]
            pos = (pos + size + 3) & ~3
        elif token in (2, 9):
            return props


def check(path, want):
    props = root_props(open(path, "rb").read())
    good = True
    for key, value in want.items():
        raw = props.get(key, b"")
        got = struct.unpack(f">{len(raw) // 4}I", raw)
        good &= got == value
        print(f"{path}: {key} = {[hex(x) for x in got]} {'ok' if got == value else f'expected {[hex(x) for x in value]}'}")
    return good


def pack(source, target):
    blob = open(source, "rb").read()
    root_props(blob)
    header = struct.pack(">8I", 0xD7B7AB1E, 64 + len(blob), 32, 32, 1, 32, 4096, 0)
    entry = struct.pack(">8I", len(blob), 64, 0, 0, 0, 0, 0, 0)
    with open(target, "wb") as out:
        out.write(header + entry + blob)


if sys.argv[1] == "pack":
    pack(sys.argv[2], sys.argv[3])
elif sys.argv[1] == "check":
    # Evaluate both so a failure reports every mismatch.
    sys.exit(not all([check(sys.argv[2], BASE), check(sys.argv[3], OVERLAY)]))
else:
    sys.exit(__doc__)
