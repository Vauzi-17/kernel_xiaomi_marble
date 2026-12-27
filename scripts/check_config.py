#!/usr/bin/env python3
"""Fail if the .config produced by olddefconfig differs from the reference config."""
import re
import sys

# Depends on the build host, not the kernel: only used by samples/, the UAPI header
# test and bpfilter, all of which are disabled in the reference config.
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
    print(f"{key}: reference {want.get(key, 'absent')}, got {got.get(key, 'absent')}")
print(f"{len(want)} reference options, {len(bad)} differ")
sys.exit(1 if bad else 0)
