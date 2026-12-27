#!/usr/bin/env python3
"""Gagal kalau .config hasil olddefconfig berbeda dari config acuan."""
import re
import sys

# Tergantung mesin build, bukan kernel: hanya dipakai samples/, tes header UAPI,
# dan bpfilter, yang semuanya mati di config acuan.
HOST_ONLY = {"CONFIG_CC_CAN_LINK", "CONFIG_CC_CAN_LINK_STATIC"}


def parse(path):
    conf = {}
    for line in open(path, encoding="utf-8"):
        if m := re.match(r"(CONFIG_\w+)=(.*)$", line):
            conf[m[1]] = m[2]
        elif m := re.match(r"# (CONFIG_\w+) is not set", line):
            conf[m[1]] = "n"
    return conf


want, got = parse(sys.argv[1]), parse(sys.argv[2])
bad = [k for k in sorted((want.keys() | got.keys()) - HOST_ONLY) if want.get(k, "n") != got.get(k, "n")]
for key in bad:
    print(f"{key}: acuan {want.get(key, 'tidak ada')}, hasil {got.get(key, 'tidak ada')}")
print(f"{len(want)} opsi acuan, {len(bad)} berbeda")
sys.exit(1 if bad else 0)
