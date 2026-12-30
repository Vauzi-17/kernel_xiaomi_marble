#!/usr/bin/env python3
"""Compare two results of block-hash: block_compare.py USED BEFORE AFTER OPEN

USED and OPEN come from "f2fs_map.py blocks". Exit 0: nothing changed. 3: only blocks of deleted files
that were still open. 1: a block of a living file changed, or the results do not belong together.
"""
import sys
import numpy

used, before, after, may_go = sys.argv[1:]


def blocks(path):
    pairs = numpy.fromstring(open(path).read(), dtype=numpy.int64, sep=" ").reshape(-1, 2)
    first, count = pairs[:, 0], pairs[:, 1]
    skipped = numpy.repeat(first - numpy.concatenate(([0], numpy.cumsum(count)[:-1])), count)
    return skipped + numpy.arange(count.sum())


a, b = (numpy.fromfile(p, dtype=numpy.uint64) for p in (before, after))
names = blocks(used)
if not len(names) or not len(names) == len(a) == len(b):
    print(f"GAGAL: {len(names)} blocks in the list, {len(a)} and {len(b)} values")
    raise SystemExit(1)
changed = names[a != b]
living = numpy.setdiff1d(changed, blocks(may_go))
print(f"{len(names)} blocks compared, {len(changed)} changed, {len(living)} of them belong to living files")
if len(living):
    print("BAD first:", *living[:10])
raise SystemExit(1 if len(living) else 3 if len(changed) else 0)
