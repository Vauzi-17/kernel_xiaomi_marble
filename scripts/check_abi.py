#!/usr/bin/env python3
"""Cocokkan simbol yang diminta modul vendor di HP dengan Module.symvers.

Beda CRC berarti kernel akan menolak modul itu ("disagrees about version of symbol").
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
        print(f"HILANG {name} (dipakai {users})")
    elif exports[name][0] != int(crc, 16):
        differ += 1
        print(f"BEDA   {name}: modul {crc}, kernel {exports[name][0]:#010x} dari {exports[name][1]} (dipakai {users})")
print(f"{total} simbol dicek, {missing} hilang, {differ} beda CRC")
sys.exit(1 if missing or differ else 0)
