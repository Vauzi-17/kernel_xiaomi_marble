#!/system/bin/sh
# Takes the place of prepdecrypt.sh, which the recovery runs before any key service is started.
# Only if everything below is as expected does the real script run and the services with it.
# Otherwise /data stays closed.
keys=/tmp/gate/vold/metadata_encryption/key
say() { echo "<4>gate: $*" > /dev/kmsg; echo "I:gate::$*" >> /tmp/recovery.log; }
stop() { say "closed: $*"; umount /tmp/gate 2> /dev/null; exit 1; }
alive() { ps -A -o NAME,ARGS | grep -v grep | grep -E "$1" > /dev/null; }

[ "$(head -n 1 /proc/marble_guard)" = "mode ro" ] || stop "the kernel does not refuse writes"
[ "$(sha256sum < /vendor/lib64/librpmb.so | cut -c1-64)" = "$(cat /data-test.rpmb)" ] || stop "wrong librpmb.so"
alive 'qseecomd|keymint|keymaster@|gatekeeper|weaver' && stop "a key service is already running"
for f in "/system/bin/android.hardware.gatekeeper@1.0-service-qti" \
         "/vendor/lib64/hw/android.hardware.gatekeeper@1.0-impl-qti.so"; do
  [ -s "$f" ] && stop "gatekeeper is in this image"
done
for p in misc persist frp keystore; do
  [ -e /dev/block/by-name/$p ] && stop "$p is reachable"
done
# The key of /data must be complete and the same as in the running Android, with nothing next to it.
mkdir -p /tmp/gate
mount -t ext4 -o ro,noload /dev/block/by-name/metadata /tmp/gate || stop "/metadata cannot be mounted"
[ "$(ls -A $keys | sort | tr '\n' ' ')" = "$(cut -d' ' -f2 /data-test.sha | sort | tr '\n' ' ')" ] ||
  stop "the key directory holds: $(ls -A $keys | tr '\n' ' ')"
while read -r sum name; do
  [ "$(sha256sum < $keys/$name | cut -c1-64)" = "$sum" ] || stop "$name differs"
done < /data-test.sha
umount /tmp/gate || stop "/metadata stays mounted"
# While starting, the recovery replaced the Android version with the SDK number. KeyMint reads these.
for p in ro.build.version.release ro.build.version.security_patch ro.vendor.build.security_patch; do
  want=$(grep "^$p=" /prop.default | cut -d= -f2)
  [ -n "$want" ] || stop "$p is not in the image"
  [ "$(getprop $p)" = "$want" ] || resetprop $p "$want"
  [ "$(getprop $p)" = "$want" ] || stop "$p is $(getprop $p)"
done
logcat -G 8M
setprop ctl.start data-notes
say "write $(/rpmb-counter 2>&1)"
say "open: key complete, Android $(getprop ro.build.version.release) $(getprop ro.build.version.security_patch)"
exec /system/bin/sh /system/bin/prepdecrypt.real.sh
