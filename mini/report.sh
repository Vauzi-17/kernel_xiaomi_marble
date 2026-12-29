# Checks that need no USB: everything goes to the kernel log, which init.c copies to `oops`.
# Only reads. Partitions are found by name and hashed, never mounted.
say() { echo "<4>report: $*" > /dev/kmsg; }
node() {
  for u in /sys/class/block/*/uevent; do
    grep -qx "PARTNAME=$1" "$u" && basename "$(dirname "$u")" && return
  done
}

sleep 5
say "kernel $(uname -r), cores online $(cat /sys/devices/system/cpu/online)"
say "$(grep MemTotal /proc/meminfo), modules $(wc -l < /proc/modules)"
for name in vbmeta_a recovery_a boot_a; do
  dev=$(node $name)
  if [ -n "$dev" ]; then
    set -- $(sha256sum "/dev/block/$dev")
    say "sha256 $name $1"
  else
    say "no partition $name"
  fi
done
while :; do
  hot=0 zones=0
  for t in /sys/class/thermal/thermal_zone*/temp; do
    v=$(cat "$t" 2> /dev/null) || continue
    zones=$((zones + 1))
    [ "$v" -gt "$hot" ] 2> /dev/null && [ "$v" -lt 200000 ] && hot=$v
  done
  say "alive $(cut -d. -f1 /proc/uptime) s, $zones zones, hottest $hot, udc $(ls /sys/class/udc | tr '\n' ' ')$(cat /sys/class/udc/*/state 2> /dev/null | tr '\n' ' ')"
  sleep 30
done
