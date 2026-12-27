#!/system/bin/sh
# Turn the tree from k66_vendor.py into an ext4 image. Runs on the phone as root, because it
# needs SELinux labels; it only writes inside its own directory.
# Usage: k66_image.sh DIR SIZE_MB   (DIR holds tree.tar and meta.tsv, gets k66.img)
set -e
cd "$1"
rm -f k66.img
mkdir -p mnt
truncate -s "$2"M k66.img
mke2fs -q -t ext4 -b 4096 -O ^has_journal -m 0 -L k66 k66.img
loop=$(losetup -f)
losetup "$loop" k66.img
trap 'umount mnt 2>/dev/null; losetup -d "$loop"' EXIT
mount -t ext4 "$loop" mnt
tar -xf tree.tar -C mnt
chcon u:object_r:vendor_file:s0 mnt
tab=$(printf '\t')
while IFS="$tab" read -r path owner mode label; do
  chown "$owner" "mnt/$path"
  chmod "$mode" "mnt/$path"
  chcon "u:object_r:$label:s0" "mnt/$path"
done < meta.tsv
echo "files $(find mnt -type f | wc -l), unlabeled $(ls -lRZ mnt | grep -c unlabeled)"
df -m mnt | tail -1
umount mnt
losetup -d "$loop"
trap - EXIT
e2fsck -fn k66.img | tail -1
sha256sum k66.img
