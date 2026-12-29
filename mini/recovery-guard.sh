#!/system/bin/sh
# Runs before the recovery starts. Takes away the device nodes of every partition that holds
# user data, keys or calibration, so that nothing here can mount, format or decrypt them.
# If that fails the phone goes back to fastboot instead.
names="userdata metadata misc persist frp rescue modemst1 modemst2 fsg fsc keystore secdata"
links="/dev/block/by-name /dev/block/bootdevice/by-name"
say() { echo "<4>guard: $*" > /dev/kmsg; }
bad=0
[ -e /dev/block/by-name/userdata ] || [ "$1" = again ] || { say "userdata not found"; bad=1; }
for p in $names; do
  node=$(readlink -f /dev/block/by-name/$p)
  case "$node" in /dev/block/sd[a-z]*[0-9]) rm -f "$node" ;; esac
  for d in $links; do rm -f $d/$p; done
  [ -e "$node" ] && [ "$node" != /dev/block/by-name/$p ] && { say "$p still at $node"; bad=1; }
done
grep -E " /(data|metadata|persist|cache) (f2fs|ext4) " /proc/mounts && bad=1
[ $bad = 0 ] && { [ "$1" = again ] || say "locked: $names"; exit 0; }
say "not safe, going to fastboot"
reboot bootloader
