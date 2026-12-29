#!/usr/bin/env python3
"""Make a copy of the vendor's librpmb.so that cannot write to the secure storage (RPMB).

The TEE has no storage of its own: it asks `qseecomd`, and that calls rpmb_ufs_write() or
rpmb_ufs_read() in this library. The write function is replaced by one that logs the request and
returns an error. The read function only passes on the two harmless requests.

Usage: rpmb_readonly.py LIBRPMB OUT
"""
from pathlib import Path
import hashlib
import struct
import sys

ORIGINAL = "c8e12a4abb92cb01"  # start of the sha256 of the only supported library
WRITE, WRITE_END, WRITE_ENTRY = 0x90C8, 0x93C0, 0x947C
READ, READ_ENTRY = 0x8D78, 0x9464
LOG, IOCTL = 0x9510, 0x95B0  # PLT entries
PACIASP = 0xD503233F
"""
write:  paciasp;  stp x29, x30, [sp, #-16]!;  mov x29, sp
        ldrb w3, [x0, #511]             // request type, big endian at 510
        mov w0, #6;  adr x1, tag;  adr x2, format;  bl __android_log_print
        mov w0, #-5;  ldp x29, x30, [sp], #16;  autiasp;  ret
read:   ldrb w8, [x0, #510];  cbnz w8, write
        ldrb w8, [x0, #511]
        cmp w8, #2;  b.eq pass          // read the write counter
        cmp w8, #4;  b.ne write         // read data
pass:   b rpmb_ufs_read's own code
tag:    "rpmb_readonly"   format: "BLOCKED request type %d"
"""
CODE = bytes.fromhex(
    "3f2303d5fd7bbfa9fd03009103fc4739c0008052e1010010220200500b01009480008012fd7bc1a8bf2303d5c0035fd6"
    "08f8473968feff3508fc47391f090071600000541f110071c1fdff5419ffff1772706d625f726561646f6e6c7900424c"
    "4f434b454420726571756573742074797065202564000000")
READ_CHECK = WRITE + 12 * 4


def word(data, at):
    return struct.unpack_from("<I", data, at)[0]


def target(data, at):
    """Where the b or bl at this address goes."""
    value = word(data, at)
    if value >> 26 not in (0x05, 0x25):
        raise SystemExit(f"no branch at {at:#x}")
    offset = value & 0x3FFFFFF
    return at + 4 * (offset - ((offset >> 25) << 26))


def patch(data):
    if not hashlib.sha256(data).hexdigest().startswith(ORIGINAL):
        raise SystemExit("unknown librpmb.so")
    if (target(data, READ_ENTRY), target(data, WRITE_ENTRY)) != (READ, WRITE) or \
            {word(data, READ), word(data, WRITE)} != {PACIASP}:
        raise SystemExit("unexpected layout")
    out = bytearray(data)
    out[WRITE:WRITE_END] = CODE.ljust(WRITE_END - WRITE, b"\0")
    struct.pack_into("<I", out, READ_ENTRY, 0x14000000 | (READ_CHECK - READ_ENTRY) // 4 & 0x3FFFFFF)
    if [target(out, READ_ENTRY), target(out, WRITE_ENTRY), target(out, WRITE + 28),
            target(out, READ_CHECK + 28)] != [READ_CHECK, WRITE, LOG, READ]:
        raise SystemExit("wrong branch after the patch")
    if any(word(out, a) >> 26 == 0x25 and target(out, a) == IOCTL for a in range(WRITE, WRITE_END, 4)):
        raise SystemExit("the write function can still reach the device")
    return bytes(out)


if __name__ == "__main__":
    result = patch(Path(sys.argv[1]).read_bytes())
    Path(sys.argv[2]).write_bytes(result)
    print(sys.argv[2], hashlib.sha256(result).hexdigest())
