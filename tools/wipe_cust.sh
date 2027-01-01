#!/system/bin/sh
# Root, from the MAIN ROM: sh wipe_cust.sh WIPE
# Deletes EVERY file on cust, Xiaomi's own too. The filesystem stays (lost+found too), so the
# loader can still read it. Without boot.cfg the loader boots the main ROM. /data is not touched.
die() { echo "STOP: $*"; exit 1; }
[ "$1" = WIPE ] || die "usage: sh wipe_cust.sh WIPE"
case $(getprop ro.product.device) in sky|pipa) ;; *) die "this phone is not sky or pipa" ;; esac
[ -z "$(getprop ro.boot.sky_loader)" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
c=${SKY_CUST:-/mnt/cust}
mkdir -p "$c"
mount -t ext4 "${SKY_CUST_DEV:-/dev/block/by-name/cust}" "$c" || die "cannot mount cust"
trap 'sync; umount "$c"' EXIT
# boot.cfg goes first: from here on the loader boots the main ROM
rm -f "$c/multiboot/boot.cfg" || die "cannot delete boot.cfg; nothing else was deleted"
sync
find "$c" -mindepth 1 -maxdepth 1 ! -name lost+found -exec rm -rf {} + || die "some files on cust could not be deleted"
echo "cust wiped."
