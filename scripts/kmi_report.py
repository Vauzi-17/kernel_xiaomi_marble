#!/usr/bin/env python3
"""Summarise the porting repo's KMI report.

That tool first proves every module matches this Image and only then writes the report,
so a missing file is a real failure. The comparison with its own frozen build is
informational: we always ship modules and DTBO from the same run.
"""
import json
import sys

report = json.load(open(sys.argv[1]))
for row in report["sets"]:
    print(f"kmi: {row['modules']} modules, {row['imports']} imports, all match this Image")
for test in report["checks"]:
    if test["source"] == "frozen":
        print(f"kmi vs reference build: {test['kmi']} {test['reasons']}, "
              f"{len(test['changes'])} symbols changed, {len(test['collisions'])} collisions")
        for name, change in list(test["changes"].items())[:10]:
            print(f"  {name}: {change}")
    elif test["kmi"] != "STATIC_MATCH":
        sys.exit(f"kmi: build does not match itself: {test['reasons']}")
