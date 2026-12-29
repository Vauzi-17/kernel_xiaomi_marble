#!/usr/bin/env python3
"""List the vendor module groups of the 6.18 port in link order, or print make arguments for one.

Usage: ext_618.py TREE order | ext_618.py TREE INDEX
"""
from pathlib import Path
import json
import sys

# Order of the reference recipes (workspace/batch-*.sh of the porting repo).
ORDER = [0, 1, 2, 3, 4, 5, 27, 6, 7, 8, 10, 11, 14, 15, 9, *range(16, 27), 12, 13]

tree = Path(sys.argv[1])
groups = json.loads((tree / "config/techpack.json").read_text())
if sorted(ORDER) != list(range(len(groups))):
    raise SystemExit(f"the port has {len(groups)} module groups, this script knows {len(ORDER)}")
if sys.argv[2] == "order":
    print(*ORDER)
    sys.exit()

index = int(sys.argv[2])
group = groups[index]
built = [tree / f"out/ext/{i}/Module.symvers" for i in ORDER[:ORDER.index(index)]]
print(f"M={tree / 'modules' / group['path']}")
print(f"MO={tree / f'out/ext/{index}'}")
print(f"KERNEL_SRC={tree / 'common'}")
print("KBUILD_EXTRA_SYMBOLS=" + " ".join(str(f) for f in built if f.is_file() and f.stat().st_size))
for arg in group["command"]:
    if "=" in arg and not arg.startswith(("M=", "MO=", "O=", "ARCH=", "LLVM", "KERNEL_SRC=", "KBUILD_EXTRA_SYMBOLS=")):
        print(arg.replace("<MODULES_SRC>", str(tree / "modules")).replace("<KERNEL_SRC>", str(tree / "common")))
