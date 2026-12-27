#!/usr/bin/env python3
"""List or print the kernel logs that mtdoops keeps in the phone's `oops` partition.

The partition holds eight 2 MB records, one per restart or panic, and survives power loss.

Usage: oops_log.py DUMP            list the records
       oops_log.py DUMP INDEX      print one record
"""
import re
import sys

RECORD = 0x200000
data = open(sys.argv[1], "rb").read()
records = {}
for pos in range(0, len(data), RECORD):
    page = data[pos:pos + RECORD].rstrip(b"\xff\0")
    index = re.search(rb"## Index: *(\d+)", page[:200])
    if index:
        records[int(index[1])] = page
if len(sys.argv) > 2:
    sys.stdout.buffer.write(records[int(sys.argv[2])] + b"\n")
else:
    for index, page in sorted(records.items()):
        reason = re.search(rb"REASON: *([^\n\t]*)", page[:600])
        times = re.findall(rb"\n<\d+>\[ *(\d+\.\d+)\]", page)
        span = f"{times[0].decode()}s to {times[-1].decode()}s" if times else "no kernel lines"
        print(index, reason[1].decode() if reason else "?", f"{len(page)} bytes", span)
