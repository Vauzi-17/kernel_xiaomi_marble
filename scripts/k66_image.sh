#!/system/bin/sh
# Turn the tree from k66_vendor.py into an ext4 image. Runs on the phone as root, for its
# mke2fs and e2fsdroid; nothing is mounted and only DIR is written. On a phone e2fsdroid
# always uses the ROM's own labels and modes, so run ext4_check.py --label on the result.
# Usage: k66_image.sh DIR SIZE_MB   (DIR holds tree.tar, gets k66.img)
set -e
cd "$1"
rm -rf k66.img tree
mkdir tree
tar -xf tree.tar -C tree
truncate -s "$2"M k66.img
mke2fs -q -t ext4 -b 4096 -I 256 -O ^has_journal,^metadata_csum -m 0 -L k66 k66.img
e2fsdroid -e -T 1230768000 -f tree -a /vendor_dlkm k66.img
e2fsck -fn k66.img | tail -1
echo "files $(find tree -type f | wc -l)"
sha256sum k66.img
