#!/system/bin/sh
# Opening the file keys rewrites three small notes in /data/unencrypted. The storage refuses that, so
# put a copy in memory on top as soon as /data is there. The recovery waits a second in between.
say() { echo "<4>notes: $*" > /dev/kmsg; }
i=0
while ! grep -q "^/dev/block/dm-.* /data f2fs ro," /proc/mounts; do
  i=$((i + 1)); [ $i -gt 3000 ] && { say "no /data"; exit 1; }
  sleep 0.02
done
cp -a /data/unencrypted /tmp/notes && [ -s /tmp/notes/key/encrypted_key ] &&
  mount --bind /tmp/notes /data/unencrypted && say "copy in place" || say "no copy"
