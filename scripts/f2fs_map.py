"""Read the map of an f2fs partition (superblock to summary area) and check writes against it.

  f2fs_map.py info  MAP                      size of the map, checkpoint, used blocks
  f2fs_map.py used  MAP SEGMENT...           number of used blocks per segment, to compare with dump.f2fs
  f2fs_map.py check MAP TRACE DEV START      every block written in TRACE must be free in MAP
  f2fs_map.py after MAP NEWMAP TRACE DEV START   and every block that is new in NEWMAP was written

MAP is a decrypted copy from block 0, at least up to the main area. TRACE is the text of the kernel's
block_rq_issue (or block_bio_queue) events for the disk DEV ("8,0"); START is the first sector of the partition on it.
"""
from pathlib import Path
import re
import struct
import sys
import zlib

BLOCK, SEGMENT, ENTRIES = 4096, 512, 4096 // 74
MAGIC = 0xF2F52010


def crc(data, seed=MAGIC):
    return ~zlib.crc32(data, ~seed & 0xFFFFFFFF) & 0xFFFFFFFF


class Map:
    def __init__(self, path):
        self.data = Path(path).read_bytes()
        sb = self.data[1024:4096]
        if struct.unpack_from("<I", sb)[0] != MAGIC:
            raise SystemExit(f"{path}: no f2fs superblock, is it still encrypted?")
        self.blocks, = struct.unpack_from("<Q", sb, 36)
        (self.n_cp, self.n_sit, self.n_nat, self.n_ssa, self.segments, _, self.cp, self.sit, self.nat,
         self.ssa, self.main) = struct.unpack_from("<11I", sb, 52)
        self.payload, = struct.unpack_from("<I", sb, 1664)
        if (sb[16:20], struct.unpack_from("<2I", sb, 20)) != (struct.pack("<I", 12), (9, 1)):
            raise SystemExit("unexpected block, segment or section size")
        if len(self.data) < self.main * BLOCK:
            raise SystemExit(f"{path}: shorter than the map")
        packs = [p for p in (self.pack(self.cp), self.pack(self.cp + SEGMENT)) if p]
        if not packs:
            raise SystemExit(f"{path}: no valid checkpoint")
        self.version, self.start, self.ck = max(packs)
        self.flags, self.total, self.start_sum = struct.unpack_from("<3I", self.ck, 132)
        self.valid_blocks, = struct.unpack_from("<Q", self.ck, 16)
        self.read_sit()

    def block(self, n, count=1):
        return self.data[n * BLOCK:(n + count) * BLOCK]

    def pack(self, start):
        def one(n):
            b = self.block(n)
            offset, = struct.unpack_from("<I", b, 164)
            if not 192 <= offset <= 4092:
                return None
            value = crc(b[:offset])
            if offset < 4092:
                value = crc(b[offset + 4:], value)
            return b if value == struct.unpack_from("<I", b, offset)[0] else None
        first = one(start)
        if not first:
            return None
        total, = struct.unpack_from("<I", first, 136)
        if not 2 < total <= SEGMENT:
            return None
        last = one(start + total - 1)
        return (struct.unpack_from("<Q", first)[0], start, first) if last and last[:8] == first[:8] else None

    def read_sit(self):
        size_sit, size_nat = struct.unpack_from("<2I", self.ck, 156)
        if self.flags & 0x400:
            bitmap = self.ck[192 + size_nat + 4:]
        elif self.payload:
            bitmap = self.block(self.start + 1, self.payload)
        else:
            bitmap = self.ck[192:]
        second = self.n_sit // 2 * SEGMENT
        if size_sit * 8 < -(-self.segments // ENTRIES):
            raise SystemExit("SIT bitmap too short")
        self.count, self.valid = [0] * self.segments, [b""] * self.segments
        for i in range(-(-self.segments // ENTRIES)):
            b = self.block(self.sit + i + (second if bitmap[i >> 3] >> (7 - (i & 7)) & 1 else 0))
            for k in range(min(ENTRIES, self.segments - i * ENTRIES)):
                self.entry(i * ENTRIES + k, b[k * 74:k * 74 + 74])
        # The newest changes are in a journal next to the summary of the current segments.
        if self.flags & 4:
            journal = self.block(self.start + self.start_sum)[507:1014]
        else:
            base = 6 if self.flags & 0x21 else 3
            journal = self.block(self.start + self.total - (base + 1) + 2)[3584:4091]
        n, = struct.unpack_from("<H", journal)
        if n > 6:
            raise SystemExit("damaged SIT journal")
        for k in range(n):
            segment, = struct.unpack_from("<I", journal, 2 + 78 * k)
            self.entry(segment, journal[6 + 78 * k:80 + 78 * k])
        self.journal = n
        if sum(self.count) != self.valid_blocks:
            raise SystemExit(f"SIT has {sum(self.count)} used blocks, the checkpoint {self.valid_blocks}")

    def entry(self, segment, raw):
        self.count[segment] = struct.unpack_from("<H", raw)[0] & 1023
        self.valid[segment] = raw[2:66]
        if int.from_bytes(raw[2:66], "big").bit_count() != self.count[segment]:
            raise SystemExit(f"segment {segment}: bitmap and count differ")

    def used(self, block):
        segment, i = divmod(block - self.main, SEGMENT)
        return self.valid[segment][i >> 3] >> (7 - (i & 7)) & 1

    def all_used(self):
        return {self.main + s * SEGMENT + i for s, bits in enumerate(self.valid) if self.count[s]
                for i in range(SEGMENT) if bits[i >> 3] >> (7 - (i & 7)) & 1}


def writes(path, dev, start):
    """Yield (operation, first block, number of blocks) relative to the partition."""
    lost = 0
    for line in open(path, encoding="utf-8", errors="replace"):
        lost += "LOST" in line
        m = re.search(r"block_(?:rq_issue|bio_queue): (\d+,\d+) (\S+) (?:\d+ \(.*?\) )?(\d+) \+ (\d+)", line)
        if not m or m[1] != dev or not re.search("[WD]", m[2]) or m[4] == "0":
            continue
        sector, count = int(m[3]) - start, int(m[4])
        if sector % 8 or count % 8:
            raise SystemExit(f"not on a block boundary: {line.strip()}")
        yield m[2], sector // 8, count // 8
    if lost:
        raise SystemExit("the trace is not complete")


def check(old, trace, dev, start):
    written, bad, area, requests = set(), [], 0, 0
    for op, first, count in writes(trace, dev, start):
        requests += 1
        if first < 0 or first + count > old.blocks:
            bad.append(f"{op} outside the partition: {first}+{count}")
            continue
        if "D" in op:
            bad.append(f"discard: {first}+{count}")
        for b in range(first, first + count):
            if b < old.main:
                area += 1
            elif b >= old.main + old.segments * SEGMENT:
                bad.append(f"{op} behind the last segment: {b}")
            else:
                written.add(b)
                if old.used(b):
                    bad.append(f"{op} over used block {b}")
    print(f"{requests} requests, {area} blocks in the map, {len(written)} different blocks in the main area")
    if not requests:
        bad.append("no writes in the trace")
    return written, bad


def main():
    command, path, *rest = sys.argv[1:]
    old = Map(path)
    if command == "info":
        print(f"map {old.main} blocks = {old.main * BLOCK} bytes, partition {old.blocks} blocks")
        print(f"checkpoint {old.version:x}, flags {old.flags:#x}, SIT journal {old.journal}")
        print(f"used {old.valid_blocks} blocks, free segments {old.count.count(0)} of {old.segments}")
        return
    if command == "used":
        print(" ".join(str(old.count[int(s)]) for s in rest) if rest else " ".join(map(str, old.count)))
        return
    new = Map(rest.pop(0)) if command == "after" else None
    written, bad = check(old, rest[0], rest[1], int(rest[2]))
    if new:
        if new.version <= old.version:
            bad.append("the new map is not newer")
        before, after = old.all_used(), new.all_used()
        missing = after - before - written
        print(f"{len(after - before)} blocks newly used, {len(before - after)} released")
        if missing:
            bad.append(f"{len(missing)} newly used blocks were never written, first {min(missing)}")
    for line in bad[:20]:
        print("BAD", line)
    print("FAILED" if bad else "every write went to free space")
    raise SystemExit(bool(bad))


main()
