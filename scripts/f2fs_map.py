"""Read the map of an f2fs partition (superblock to summary area) and check writes against it.

  f2fs_map.py info  MAP                      size of the map, checkpoint, used blocks
  f2fs_map.py used  MAP SEGMENT...           number of used blocks per segment, to compare with dump.f2fs
  f2fs_map.py check MAP TRACE DEV START      every block written in TRACE must be free in MAP
  f2fs_map.py after MAP NEWMAP TRACE DEV START   and every block that is new in NEWMAP was written
  f2fs_map.py list  MAP NEWMAP TRACE DEV START   "first count" of the written blocks that are in use

A block of a file that was deleted but still open at the last checkpoint may be written over: every
mount frees those. Its owner is looked up in MAP; one that cannot be told counts as a violation.

  f2fs_map.py diff  MAP NEWMAP                   without a trace: what one mount has cleaned up. Every
                                                 file but the deleted ones must keep its block count.

  f2fs_map.py blocks MAP USED OPEN               "first count" of all used blocks into the file USED, and into
                                                 OPEN those of deleted files that were still open and
                                                 those whose owner cannot be told

  f2fs_map.py next MAP                           block and version mark (hex) where data that was synced
                                                 after the checkpoint would begin. If the last bytes
                                                 4084 to 4091 of that block hold the mark, there is some,
                                                 it lies in "free" space, and only a mount recovers it.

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
        self.read_owners()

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
        journal = self.journal_at(1)
        n, = struct.unpack_from("<H", journal)
        if n > 6:
            raise SystemExit("damaged SIT journal")
        for k in range(n):
            segment, = struct.unpack_from("<I", journal, 2 + 78 * k)
            self.entry(segment, journal[6 + 78 * k:80 + 78 * k])
        self.journal = n
        # The checkpoint also counts blocks that a file has reserved but never written; they have no
        # place yet. Nodes are never reserved, so those are compared exactly, in read_owners().
        self.reserved = self.valid_blocks - sum(self.count)
        if self.reserved < 0:
            raise SystemExit(f"SIT has {sum(self.count)} used blocks, the checkpoint {self.valid_blocks}")

    def entry(self, segment, raw):
        self.count[segment] = struct.unpack_from("<H", raw)[0] & 1023
        self.valid[segment] = raw[2:66]
        if int.from_bytes(raw[2:66], "big").bit_count() != self.count[segment]:
            raise SystemExit(f"segment {segment}: bitmap and count differ")

    def journal_at(self, kind):
        """The NAT (0) or SIT (1) journal, next to the summary of the current hot or cold data segment."""
        if self.flags & 4:
            return self.block(self.start + self.start_sum)[507 * kind:507 * kind + 507]
        return self.data_summary(2 * kind)[3584:4091]

    def data_summary(self, kind):
        return self.block(self.start + self.total - ((6 if self.flags & 0x21 else 3) + 1) + kind)

    def read_owners(self):
        """Orphan inodes, the NAT journal and the summaries of the current segments."""
        first = self.start + 1 + self.payload
        self.orphans = set()
        for n in range(first, self.start + self.start_sum) if self.flags & 2 else ():
            b = self.block(n)
            count, = struct.unpack_from("<I", b, 4088)
            if count > 1020:
                raise SystemExit("damaged orphan block")
            self.orphans.update(struct.unpack_from(f"<{count}I", b))
        journal = self.journal_at(0)
        n, = struct.unpack_from("<H", journal)
        if n > 38:
            raise SystemExit("damaged NAT journal")
        self.nat_journal = {}
        for k in range(n):
            nid, _, ino = struct.unpack_from("<IBI", journal, 2 + 13 * k)
            self.nat_journal[nid] = ino
        size_sit, _ = struct.unpack_from("<2I", self.ck, 156)
        self.nat_bitmap = self.ck[192 + (4 if self.flags & 0x400 else 0 if self.payload else size_sit):]
        nodes, data = struct.unpack_from("<3I", self.ck, 36), struct.unpack_from("<3I", self.ck, 84)
        filled = struct.unpack_from("<3H", self.ck, 116)
        self.current = {segment: None for segment in nodes}
        if self.flags & 4:
            n, offset = self.start + self.start_sum, 1014
            for segment, count in zip(data, filled):
                entries = b""
                for _ in range(count):
                    entries += self.block(n)[offset:offset + 7]
                    offset += 7
                    if offset + 7 > 4091:
                        n, offset = n + 1, 0
                self.current[segment] = entries
        else:
            self.current.update({segment: self.data_summary(k)[:3584] for k, segment in enumerate(data)})
        if self.flags & 0x21:
            self.current.update({segment: self.data_summary(3 + k)[:3584] for k, segment in enumerate(nodes)})
        self.nodes = set(nodes)
        found = sum(n for segment, n in enumerate(self.count) if n and (segment in self.nodes or (
            segment not in self.current and self.data[(self.ssa + segment) * BLOCK + 4091] == 1)))
        wanted, = struct.unpack_from("<I", self.ck, 144)
        if found != wanted:
            raise SystemExit(f"SIT has {found} node blocks, the checkpoint {wanted}")
        self.node_blocks = found

    def owner(self, block):
        """(inode, is a node block) of a used block, or None."""
        segment, i = divmod(block - self.main, SEGMENT)
        summary = self.block(self.ssa + segment)
        node = summary[4091] == 1
        if segment in self.current:
            summary, node = self.current[segment], segment in self.nodes
            if summary is None or len(summary) < 7 * i + 7:
                return None
        nid, = struct.unpack_from("<I", summary, 7 * i)
        if nid in self.nat_journal:
            return self.nat_journal[nid], node
        n = nid // 455
        at = self.nat + 2 * n - n % SEGMENT + (SEGMENT if self.nat_bitmap[n >> 3] >> (7 - (n & 7)) & 1 else 0)
        if at >= self.ssa:
            return None
        return struct.unpack_from("<I", self.block(at), nid % 455 * 9 + 1)[0], node

    def used(self, block):
        segment, i = divmod(block - self.main, SEGMENT)
        return self.valid[segment][i >> 3] >> (7 - (i & 7)) & 1

    def all_used(self, other=None):
        """All used blocks, or only those that are not used in the other map."""
        for s, bits in enumerate(self.valid):
            if self.count[s] and not (other and other.valid[s] == bits):
                for i in range(SEGMENT):
                    mask = 128 >> (i & 7)
                    if bits[i >> 3] & mask and not (other and other.valid[s][i >> 3] & mask):
                        yield self.main + s * SEGMENT + i


def writes(path, dev, start):
    """Yield (operation, first block, number of blocks) relative to the partition."""
    lost = 0
    for line in open(path, encoding="utf-8", errors="replace"):
        lost += "LOST" in line
        entries = re.match(r"# entries-in-buffer/entries-written: (\d+)/(\d+)", line)
        lost += bool(entries and entries[1] != entries[2])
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
    written, bad, area, requests, orphan = set(), [], 0, 0, [0, 0]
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
                    ino, node = old.owner(b) or (None, 0)
                    if ino in old.orphans:
                        orphan[node] += 1
                    else:
                        bad.append(f"{op} over used block {b} of inode {ino}")
    print(f"{requests} requests, {area} blocks in the map, {len(written)} different blocks in the main area")
    print(f"{len(old.orphans)} deleted files were open; {orphan[0]} of their data and {orphan[1]} of their "
          f"node blocks were written over")
    if not requests:
        bad.append("no writes in the trace")
    return written, bad


def difference(old, new):
    """Compare two maps when only the deleted files that were still open may be gone."""
    change, moved, hidden, bad = {}, [0, 0], [0, 0], []
    for side, map_, other in ((0, old, new), (1, new, old)):
        for block in map_.all_used(other):
            moved[side] += 1
            who = map_.owner(block)
            if who is None:  # a node in a current segment; its owner stands only in the block itself
                hidden[side] += 1
            elif who[1] is False or who[0] in old.orphans:
                change[who] = change.get(who, 0) + (1 if side else -1)
    inodes = [struct.unpack_from("<I", m.ck, 148)[0] for m in (old, new)]
    fewer = old.node_blocks - new.node_blocks
    data = {ino: n for (ino, node), n in change.items() if n and ino not in old.orphans}
    gone = [-sum(n for (ino, node), n in change.items() if ino in old.orphans and node is kind)
            for kind in (False, True)]
    print(f"{new.version - old.version} checkpoints later: {moved[0]} blocks released, {moved[1]} newly used")
    print(f"deleted files that were open: {len(old.orphans)} before, {len(new.orphans)} now; "
          f"{gone[0]} of their data and {gone[1]} of their node blocks are gone")
    print(f"{inodes[0] - inodes[1]} inodes and {fewer} nodes fewer, "
          f"{hidden[0]} released and {hidden[1]} new nodes in current segments")
    if data:
        bad.append(f"{len(data)} other files have more or fewer data blocks: {dict(list(data.items())[:5])}")
    if inodes[0] - inodes[1] != len(old.orphans):
        bad.append("the number of files that are gone is not the number of deleted files")
    if not gone[1] <= fewer <= gone[1] + hidden[0]:
        bad.append("other files have more or fewer nodes")
    if new.orphans or new.version <= old.version:
        bad.append("this is not a cleaned up file system")
    for line in bad:
        print("BAD", line)
    print("FAILED" if bad else "only the deleted files are gone")
    return bool(bad)


def ranges(blocks):
    start = last = None
    for b in blocks:
        if start is not None and b != last + 1:
            yield start, last + 1 - start
            start = None
        start = b if start is None else start
        last = b
    if start is not None:
        yield start, last + 1 - start


def main():
    command, path, *rest = sys.argv[1:]
    old = Map(path)
    if command == "blocks":
        may_go = (b for b in old.all_used() if (old.owner(b) or (None,))[0] in old.orphans | {None}) if old.orphans else ()
        for name, blocks in zip(rest, (old.all_used(), may_go)):
            found = list(ranges(blocks))
            Path(name).write_text("".join(f"{first} {count}\n" for first, count in found), newline="\n")
            print(f"{name}: {sum(count for _, count in found)} blocks in {len(found)} ranges")
        return
    if command == "info":
        print(f"map {old.main} blocks = {old.main * BLOCK} bytes, partition {old.blocks} blocks")
        print(f"checkpoint {old.version:x}, flags {old.flags:#x}, SIT journal {old.journal}")
        print(f"deleted files that were open: {len(old.orphans)}")
        print(f"used {old.valid_blocks - old.reserved} blocks, {old.node_blocks} of them nodes, "
              f"{old.reserved} more only reserved, free segments {old.count.count(0)} of {old.segments}")
        return
    if command == "next":
        segment, offset = struct.unpack_from("<I", old.ck, 40)[0], struct.unpack_from("<H", old.ck, 70)[0]
        mark = old.version
        if old.flags & 0x40:
            mark |= struct.unpack_from("<I", old.ck, struct.unpack_from("<I", old.ck, 164)[0])[0] << 32
        print(old.main + segment * SEGMENT + offset, f"{mark & 0xFFFFFFFFFFFFFFFF:016x}")
        return
    if command == "used":
        print(" ".join(str(old.count[int(s)]) for s in rest) if rest else " ".join(map(str, old.count)))
        return
    new = Map(rest.pop(0)) if command in ("after", "list", "diff") else None
    if command == "diff":
        raise SystemExit(difference(old, new))
    if command == "list":
        written = {b for _, first, count in writes(rest[0], rest[1], int(rest[2])) for b in range(first, first + count)}
        for first, count in ranges(sorted(b for b in written if new.used(b))):
            print(first, count)
        return
    written, bad = check(old, rest[0], rest[1], int(rest[2]))
    if new:
        if new.version <= old.version:
            bad.append("the new map is not newer")
        gained, lost = set(new.all_used(old)), sum(1 for _ in old.all_used(new))
        missing = gained - written
        print(f"{len(gained)} blocks newly used, {lost} released")
        if missing:
            bad.append(f"{len(missing)} newly used blocks were never written, first {min(missing)}")
    for line in bad[:20]:
        print("BAD", line)
    if len(bad) > 20:
        print(f"BAD and {len(bad) - 20} more")
    print("FAILED" if bad else "every write went to free space")
    raise SystemExit(bool(bad))


main()
