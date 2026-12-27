#!/usr/bin/env python3
"""Buat daftar simbol dan CRC yang diminta kumpulan .ko dari kernel (bukan dari sesama modul).

Pemakaian: extract_abi.py FOLDER_KO > abi/vendor-modules-5.10.tsv
"""
import pathlib
import struct
import sys


def sections(data):
    off, = struct.unpack_from("<Q", data, 0x28)
    size, count, strndx = struct.unpack_from("<3H", data, 0x3A)
    heads = [struct.unpack_from("<IIQQQQIIQQ", data, off + i * size) for i in range(count)]
    names = heads[strndx][4]
    for h in heads:
        end = data.index(b"\0", names + h[0])
        yield data[names + h[0]:end].decode(), h, data[h[4]:h[4] + h[5]] if h[1] != 8 else b""


want, provided, conflicts = {}, set(), 0
files = sorted(pathlib.Path(sys.argv[1]).glob("*.ko"))
for path in files:
    data = path.read_bytes()
    secs = list(sections(data))
    for name, head, body in secs:
        if name == "__versions":
            for i in range(0, len(body), 64):
                crc, = struct.unpack_from("<Q", body, i)
                sym = body[i + 8:i + 64].split(b"\0")[0].decode()
                want.setdefault(sym, {}).setdefault(crc & 0xFFFFFFFF, []).append(path.stem)
        elif name == ".symtab":
            strs = secs[head[6]][2]
            for i in range(0, len(body), 24):
                n, = struct.unpack_from("<I", body, i)
                shndx, = struct.unpack_from("<H", body, i + 6)
                sym = strs[n:strs.index(b"\0", n)].decode()
                if shndx and sym.startswith("__ksymtab_"):
                    provided.add(sym[len("__ksymtab_"):])

rows = 0
print("# simbol\tcrc\tjumlah modul pemakai")
for sym in sorted(want):
    if sym in provided:
        continue
    if len(want[sym]) > 1:
        conflicts += 1
        print(f"KONFLIK {sym} {want[sym]}", file=sys.stderr)
        continue
    (crc, users), = want[sym].items()
    print(f"{sym}\t{crc:#010x}\t{len(users)} modul")
    rows += 1
print(f"{len(files)} modul, {rows} simbol dari kernel, {len(provided)} diekspor modul, {conflicts} konflik", file=sys.stderr)
