#!/system/bin/sh
# State of the recovery every 30 s in the kernel log, and back to fastboot after 15 minutes
# unless /tmp/keep exists.
say() { echo "<4>report: $*" > /dev/kmsg; }
one() { tr '\n' ' ' 2> /dev/null; }
# What ADB itself and the USB driver say about a lost connection.
usb_details() {
  logcat -d -s adbd:V 2> /dev/null | tail -n 12 | while read -r l; do say "adbd: $l"; done
  head -n 25 /proc/marble_usb 2> /dev/null | cut -c1-300 | while read -r l; do say "usb: $l"; done
}
say "kernel $(uname -r), cores $(cat /sys/devices/system/cpu/online), modules $(cat /proc/modules | wc -l)"
# The first start of ADB can fail because init restarts it at once. Normally the recovery program
# sets up USB again a few seconds later.
if [ -z "$(getprop init.svc.recovery)" ]; then
  sleep 5
  setprop sys.usb.config none; sleep 2; setprop sys.usb.config adb
fi
retried=0
was=
while :; do
  sh /guard.sh again
  up=$(cut -d. -f1 /proc/uptime)
  say "alive $up s, udc $(cat /sys/class/udc/*/state | one), usb $(getprop sys.usb.state)/$(getprop init.svc.adbd), recovery $(getprop init.svc.recovery)"
  say "input $(grep '^N:' /proc/bus/input/devices | cut -d'"' -f2 | one)"
  say "panel $(cat /sys/class/drm/card*-DSI-1/status /sys/class/drm/card*-DSI-1/enabled 2> /dev/null | one), battery $(cat /sys/class/power_supply/battery/capacity /sys/class/power_supply/battery/temp 2> /dev/null | one), adsp $(cat /sys/class/remoteproc/*/state 2> /dev/null | one)"
  say "data mounts: $(grep -cE ' /(data|metadata|persist|cache) (f2fs|ext4) ' /proc/mounts), security: $(getprop init.svc.qseecomd)/$(getprop init.svc.keymint-qti)/$(getprop init.svc.gatekeeper-1-0-qti)"
  now=$(cat /sys/class/udc/*/state | one)
  case "$was/$now" in configured*/configured*) ;; configured*) usb_details ;; esac
  was=$now
  # ADB can miss its first start, so start it once more.
  if [ "$up" -gt 60 ] && [ $retried = 0 ] && ! grep -q configured /sys/class/udc/*/state; then
    retried=1
    say "USB is not configured, starting ADB again"
    usb_details
    setprop sys.usb.config none; sleep 2; setprop sys.usb.config adb
  fi
  [ "$up" -gt 900 ] && [ ! -e /tmp/keep ] && { say "time limit reached, going to fastboot"; sleep 1; reboot bootloader; }
  sleep 30
done
