#!/usr/bin/env python3
"""Check the symbols required by the phone's vendor modules against Module.symvers.

A CRC mismatch means the kernel will reject the module ("disagrees about version of symbol").
"""
import sys

exports = {}
for line in open(sys.argv[2], encoding="utf-8"):
    crc, name, owner = line.split("\t")[:3]
    exports[name] = (int(crc, 16), owner)

total = missing = differ = 0
for line in open(sys.argv[1], encoding="utf-8"):
    if line.startswith("#"):
        continue
    name, crc, users = line.rstrip("\n").split("\t")
    total += 1
    if name not in exports:
        missing += 1
        print(f"MISSING {name} (used by {users})")
    elif exports[name][0] != int(crc, 16):
        differ += 1
        print(f"DIFFERS {name}: module {crc}, kernel {exports[name][0]:#010x} from {exports[name][1]} (used by {users})")
print(f"{total} symbols checked, {missing} missing, {differ} CRC mismatches")
sys.exit(1 if missing or differ else 0)
