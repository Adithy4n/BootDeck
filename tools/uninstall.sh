#!/system/bin/sh
# Root, from the MAIN ROM: sh uninstall.sh IMGTOOL ERASE
# Removes one test ROM (SKY_ROM=NAME, default rom) from cust and /data. Other ROMs stay. The boot slot is not touched: the
# loader stays and boots the main ROM when there is no boot.cfg. Real userdata is not touched.
img=$1
die() { echo "STOP: $*"; exit 1; }
. "$(dirname "$0")/rom.sh"     # sets rom and romdir from SKY_ROM
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || die "skytool not found (set SKYTOOL)"
[ "$2" = ERASE ] || die "usage: sh uninstall.sh IMGTOOL ERASE"
case $(getprop ro.product.device) in sky|pipa) ;; *) die "this phone is not sky or pipa" ;; esac
[ -z "$(getprop ro.boot.sky_loader)" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
[ -x "$img" ] || die "imgtool not found or not executable: $img"
right_imgtool "$img"

# 1. cust: this ROM's entry and folder; /multiboot too if no other ROM is left
mkdir -p /mnt/cust
mount -t ext4 /dev/block/by-name/cust /mnt/cust || die "cannot mount cust"
cfg=/mnt/cust/multiboot/boot.cfg
# the entry goes first: from here on the loader cannot start this ROM
# only a boot.cfg the loader could not read either is thrown away whole
others=
if [ -f $cfg ] && list=$("$SKYTOOL" cfg list $cfg); then others=$(echo "$list" | grep -v "^$rom ") || others=; fi
if [ -n "$others" ]; then
    { "$SKYTOOL" cfg remove $cfg $cfg.new && sync && mv $cfg.new $cfg; } ||
        { rm -f $cfg.new; umount /mnt/cust; die "cannot change boot.cfg; nothing was erased"; }
else
    rm -f $cfg
    sync
    rm -rf /mnt/cust/multiboot
fi
sync
rm -rf "/mnt/cust/roms/$romdir"
rmdir /mnt/cust/roms 2>/dev/null
sync
umount /mnt/cust

# 2. test images
"$img" unmap || die "test images are still in use; reboot and run again"
for n in super userdata_sky metadata misc; do
    ls /data/gsi/test/$rom/$n.img* >/dev/null 2>&1 || continue
    "$img" delete $n || die "could not delete $n"
done
rm -rf /data/gsi/test/$rom /metadata/gsi/test/$rom
echo "$rom erased."
