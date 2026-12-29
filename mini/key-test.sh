#!/system/bin/sh
# Can this kernel talk to the security chip? Runs inside the locked recovery image, started by
# hand over ADB: setsid nohup sh /key-test.sh > /dev/null 2>&1 < /dev/null &
#
# Nothing can be written to the secure storage: librpmb.so in this image refuses it. That is
# checked three ways: the library in use, the write counter, and the kernel's list of commands.
# Gatekeeper is not in the image. The recovery program is stopped first, because it deletes all
# keys when it finds key services but no /metadata.
out=/tmp/keys
log=$out/log.txt
lib=/vendor/lib64/librpmb.so
trace=/sys/kernel/tracing
services='qseecomd|keymint-service|keymaster@|keystore2'
[ -e $out ] && { echo "already ran"; exit 1; }
mkdir -p $out
up() { cut -d. -f1 /proc/uptime; }
say() { echo "$(up) $*" >> $log; echo "<4>keytest: $*" > /dev/kmsg; }
alive() { ps -A -o NAME,ARGS | grep -v grep | grep -E "$1" > /dev/null; }

finish() { # result
  result=$1
  for s in keystore2 keymint-qti keymaster-4-1-qti qseecomd; do setprop ctl.stop $s; done
  for i in 1 2 3 4 5; do alive "$services" || break; sleep 1; done
  echo 0 > $trace/tracing_on
  cat $trace/trace > $out/trace.txt
  # A write is OUT, OUT, IN and a read is OUT, IN.
  sent=$(grep -c 'raw=b5' $out/trace.txt)
  answered=$(grep -c 'raw=a2' $out/trace.txt)
  say "commands: out $sent, in $answered"
  [ "$sent" = "$answered" ] || result="FAILED: a write reached the storage"
  if alive "$services"; then
    result="FAILED: services do not stop, counter not read again"
  elif [ -n "$before" ]; then
    after=$(/rpmb-counter 2>&1)
    say "write counter: $before, $after"
    [ "$before" = "$after" ] || result="FAILED: write counter"
  fi
  logcat -d -b all > $out/logcat.txt 2>&1
  dmesg > $out/dmesg.txt
  say "refused writes: $(grep -c 'BLOCKED request' $out/logcat.txt)"
  say "$result"
  echo "$result" > $out/result.txt
  exit
}
fail() { say "stopped: $*"; finish "FAILED: $*"; }
wait_for() { # seconds, description, command...
  n=$1 what=$2; shift 2
  while ! "$@"; do n=$((n - 1)); [ $n -le 0 ] && fail "timeout, not reached: $what"; sleep 1; done
  say "$what: ok"
}
prop_is() { [ "$(getprop "$1")" = "$2" ]; }

before=
say "kernel $(uname -r), Android $(getprop ro.build.version.release) $(getprop ro.build.version.security_patch)"
# 1. Nothing of the user's within reach, and the locked library in place.
for p in userdata metadata misc persist frp keystore; do
  [ -e /dev/block/by-name/$p ] && fail "$p is reachable"
done
grep -qE ' /(data|metadata|persist|mnt/vendor/persist) (f2fs|ext4) ' /proc/mounts && fail "a data partition is mounted"
[ "$(sha256sum < $lib | cut -c1-64)" = "$(cat /key-test.sha)" ] || fail "wrong librpmb.so"
[ "$(find / -xdev -name 'librpmb.so' 2> /dev/null | wc -l)" = 1 ] || fail "more than one librpmb.so"
alive 'qseecomd|keymint|keymaster@|gatekeeper|weaver|keystore2' && fail "a key service is already running"
# 2. The recovery program must be gone.
setprop ctl.stop recovery
wait_for 10 "recovery program stopped" eval '! alive "/system/bin/recovery|^recovery"'
# While starting, it replaced the Android version with the SDK number. KeyMint reads these.
for p in ro.build.version.release ro.build.version.security_patch ro.vendor.build.security_patch; do
  want=$(grep "^$p=" /prop.default | cut -d= -f2)
  [ -n "$want" ] || fail "$p is not in the image"
  prop_is $p "$want" || { say "$p was $(getprop $p)"; resetprop $p "$want"; }
  prop_is $p "$want" || fail "$p is $(getprop $p), not $want"
done
say "Android $(getprop ro.build.version.release) $(getprop ro.build.version.security_patch)"
# 3. Count, and let the kernel list every command to the secure storage.
first=$(/rpmb-counter 2>&1) || fail "counter: $first"
[ "$(/rpmb-counter 2>&1)" = "$first" ] || fail "the counter does not read the same twice"
before=$first
[ -e $trace/tracing_on ] || mount -t tracefs tracefs $trace
echo 0 > $trace/tracing_on
echo 'lun==49476' > $trace/events/scsi/scsi_dispatch_cmd_start/filter || fail "no command trace"
echo 1 > $trace/events/scsi/scsi_dispatch_cmd_start/enable
echo > $trace/trace
echo 1 > $trace/tracing_on
# 4. The daemon that lends the chip its storage.
setprop vendor.sys.listeners.registered false
setprop ctl.start qseecomd
wait_for 15 "listeners registered" prop_is vendor.sys.listeners.registered true
pid=$(pidof qseecomd)
[ -n "$pid" ] || fail "qseecomd died"
for p in $pid; do
  grep -o '/[^ ]*librpmb[^ ]*' /proc/$p/maps
done | sort -u > $out/maps.txt
[ "$(cat $out/maps.txt)" = $lib ] || fail "qseecomd uses $(cat $out/maps.txt)"
# 5. Both services, as the recovery does: its manifest lists Keymaster 4.1 too, and keystore waits
# for everything in there. Then keystore with an empty database in RAM.
setprop ctl.start keymaster-4-1-qti
setprop ctl.start keymint-qti
sleep 3
alive keymaster@ || fail "Keymaster died"
alive keymint-service || fail "KeyMint died"
alive 'gatekeeper|weaver|/system/bin/recovery' && fail "a forbidden program is running"
mkdir -p /tmp/misc/keystore
setprop ctl.start keystore2
sleep 3
alive keystore2 || fail "keystore died"
# 6. A temporary key made by the chip: encrypt, decrypt, compare.
head -c 1000 /dev/urandom | sha256sum > $out/plain
i=0
until timeout 10 keystore_cli_v2 encrypt --name=keytest --in=$out/plain --out=$out/cipher --seclevel=tee >> $out/cli.txt 2>&1 && [ -s $out/cipher ]; do
  i=$((i + 1)); [ $i -ge 5 ] && fail "encrypt: $(tail -n 1 $out/cli.txt)"; sleep 2
done
grep -qF "$(cut -c1-32 $out/plain)" $out/cipher && fail "the cipher text is readable"
timeout 20 keystore_cli_v2 decrypt --name=keytest --in=$out/cipher --out=$out/plain2 --seclevel=tee >> $out/cli.txt 2>&1
cmp -s $out/plain $out/plain2 || fail "decrypt: $(tail -n 1 $out/cli.txt)"
say "key made, encrypted and decrypted"
finish "PASSED"
