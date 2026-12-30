#!/system/bin/sh
# Runs before the recovery starts. Takes away the device nodes of every partition that holds
# user data, keys or calibration, so that nothing here can mount, format or decrypt them.
# If that fails the phone goes back to fastboot instead.
names="userdata metadata misc persist frp rescue modemst1 modemst2 fsg fsc keystore secdata"
links="/dev/block/by-name /dev/block/bootdevice/by-name"
log=/dev/block/by-name/oops
say() { echo "<4>guard: $*" > /dev/kmsg; }
missing() { for p in $names; do [ -b /dev/block/by-name/$p ] || echo $p; done; }
bad=0
# The rescue image writes the saved map of userdata and all of metadata back. It has no recovery
# program and no keys.
[ -e /rescue ] && names=${names#userdata metadata }
mounted='.*'
parts="data|metadata|persist|cache"
if [ -e /data-test.sha ]; then
  # This image opens the real /data to read it. Only with a kernel that refuses every write.
  names=${names#userdata metadata }
  mounted='rw,.*'
  # Later the write test may open userdata by hand. Then /data may be writable, but nothing else.
  mode=$(head -n 1 /proc/marble_guard)
  if [ "$1" = again ] && [ "$mode" = "mode data" ]; then
    parts="metadata|persist|cache"
  else
    [ "$mode" = "mode ro" ] || { say "the kernel does not refuse writes"; bad=1; }
  fi
fi
if [ "$1" != again ]; then
  # Without an fstab, init does not wait for the storage. The phone has all of these, and one that
  # appears after this script would come back.
  i=0
  while [ -n "$(missing)" ] && [ $i -lt 100 ]; do i=$((i + 1)); sleep 0.1; done
  say "partitions complete after $i waits"
  [ -z "$(missing)" ] || { say "not found: $(missing | tr '\n' ' ')"; bad=1; }
fi
if [ -e /data-test.sha ] && [ "$1" != again ]; then
  # The recovery asks the boot service before it mounts /data, and that needs a /misc. It gets a copy.
  dd if=/dev/block/by-name/misc of=/misc.img bs=1048576 2> /dev/null
  [ "$(stat -c %s /misc.img)" = 4194304 ] || say "no copy of misc"
fi
for p in $names; do
  node=$(readlink -f /dev/block/by-name/$p)
  case "$node" in /dev/block/sd[a-z]*[0-9]) rm -f "$node" ;; esac
  for d in $links; do rm -f $d/$p; done
  [ -e "$node" ] && [ "$node" != /dev/block/by-name/$p ] && { say "$p still at $node"; bad=1; }
done
grep -E " /($parts) (f2fs|ext4) $mounted" /proc/mounts && { say "a data partition is mounted"; bad=1; }
[ $bad = 0 ] && { [ "$1" = again ] || say "locked: $names"; exit 0; }
say "not safe, going to fastboot"
# The reason would be lost, so keep the kernel log in record 5 of the phone's own log partition.
[ -b "$(readlink -f $log)" ] && dmesg | tail -c 2097152 | dd of=$log bs=1048576 seek=10 conv=notrunc 2> /dev/null
sync
reboot bootloader
