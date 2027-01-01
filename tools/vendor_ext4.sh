#!/system/bin/sh
# Root: sh vendor_ext4.sh vendor.img  (copies an erofs or ext4 vendor into ext4 on sky_vendor_a)
set -e
src=$1
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || { echo "STOP: skytool not found (set SKYTOOL)"; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
dev=/dev/block/mapper/sky_vendor_a
[ -f "$src" ] && [ -b "$dev" ] || { echo "STOP: missing image or $dev"; exit 1; }
mkdir -p /mnt/sky_src /mnt/sky_dst
trap 'umount /mnt/sky_dst 2>/dev/null; umount /mnt/sky_src 2>/dev/null' EXIT
blockdev --setrw "$dev"
mount -t erofs -o ro,loop "$src" /mnt/sky_src 2>/dev/null ||
    mount -t ext4 -o ro,loop,noload "$src" /mnt/sky_src ||
    { echo "STOP: vendor is neither erofs nor ext4"; exit 1; }
mke2fs -q -t ext4 -b 4096 "$dev"
mount -t ext4 "$dev" /mnt/sky_dst
cp -a /mnt/sky_src/. /mnt/sky_dst/ ||
    { df -k /mnt/sky_dst; echo "STOP: could not copy vendor into the ext4 image"; exit 1; }
# owners, modes, labels and capabilities must survive; then patch the fstab
"$SKYTOOL" vendor-fix /mnt/sky_src /mnt/sky_dst
sync
