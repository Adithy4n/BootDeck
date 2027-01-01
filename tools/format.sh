#!/system/bin/sh
# Root, from the MAIN ROM: sh format.sh IMGTOOL FORMAT
# metadata gets the filesystem the ROM's fstab names. userdata stays blank: it is encrypted, so
# only the ROM can format it (on its next boot). If the type cannot be used, metadata stays blank too.
# FIRST instead of FORMAT: the images were just created blank, so only metadata is formatted.
# SKY_ROM=NAME: that ROM only. Wipes the TEST ROM's data: deletes its userdata, metadata and misc images and creates them blank.
# super, cust, boot and the real userdata are not touched.
img=$1
here=$(cd "$(dirname "$0")" && pwd)
. "$(dirname "$0")/rom.sh"     # sets rom and romdir from SKY_ROM
die() { echo "STOP: $*"; exit 1; }
[ "$2" = FORMAT ] || [ "$2" = FIRST ] || die "usage: sh format.sh IMGTOOL FORMAT"
case $(getprop ro.product.device) in sky|pipa) ;; *) die "this phone is not sky or pipa" ;; esac
[ -z "$(getprop ro.boot.sky_loader)" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
[ -x "$img" ] || die "imgtool not found or not executable: $img"
right_imgtool "$img"
ls /data/gsi/test/$rom/super.img* >/dev/null 2>&1 || die "no test ROM is installed"

# read what the ROM expects before anything is deleted
info=
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || SKYTOOL=
if [ -n "$SKYTOOL" ]; then
    c=$here/cust_ro
    mkdir -p "$c"
    if mount -o ro -t ext4 /dev/block/by-name/cust "$c" 2>/dev/null || mount -t ext4 /dev/block/by-name/cust "$c" 2>/dev/null; then
        info=$("$SKYTOOL" rom-fstab "$c/roms/$romdir/vendor_boot.img") || info=
        umount "$c"
    fi
    rmdir "$c" 2>/dev/null
fi
if [ -n "$info" ]; then echo "ROM fstab:"; echo "$info"; else echo "NOTE: the ROM's fstab could not be read"; fi
case $info in *"data "*" no"*) echo "WARNING: /data or /metadata is not formattable; the ROM may not accept a blank image" ;; esac
fs=$(echo "$info" | awk '$1 == "metadata" {print $2}')
mkfs=
case $fs in
    ext4) mkfs="${MKE2FS:-/system/bin/mke2fs} -F -t ext4 -b 4096" ;;
    f2fs) mkfs="${MKF2FS:-/system/bin/make_f2fs} -f -g android" ;;
esac
[ -n "$mkfs" ] && [ -x "${mkfs%% *}" ] || mkfs=
[ -n "$mkfs" ] || echo "NOTE: metadata stays blank; the ROM formats it"

if [ "$2" = FORMAT ]; then
"$img" unmap || die "test images are still in use; reboot and run again"
# room for the new data is checked while the old one is still there: what it uses comes back
back=0
for f in /data/gsi/test/$rom/userdata_sky.img*; do [ ! -f "$f" ] || back=$((back + $(stat -c %s "$f") / 1048576)); done
free=$(df -Pk /data | awk 'END{print int($4/1024)}')
[ $((${free:-0} + back)) -ge $((data_mib + 8192 + 68)) ] ||
    die "not enough space for $data_mib MiB of data: $((${free:-0} + back)) MiB would be free, and 8192 stay free. Nothing was deleted"
# all three go before any is made again: old metadata must never meet new userdata
for n in userdata_sky metadata misc; do
    ls /data/gsi/test/$rom/$n.img* >/dev/null 2>&1 || continue
    "$img" delete $n || die "could not delete $n; run Format again"
done
sh "$here/space.sh" 0 || die "not enough space; free some and run Format again"
for spec in userdata_sky:$data_mib metadata:64 misc:4; do
    n=${spec%:*}
    echo "creating blank $n (${spec#*:} MiB)..."
    "$img" create $n ${spec#*:} || die "could not create $n; run Format again"
done
fi
if [ -n "$mkfs" ]; then
    echo "formatting metadata as $fs..."
    dev=$("$img" map metadata) || die "could not map metadata; run Format again"
    $mkfs "$dev" && ok=1 || ok=
    sync
    "$img" unmap-image metadata || die "could not unmap metadata; reboot the phone"
    if [ -z "$ok" ]; then
        # a half made filesystem must not stay: go back to blank
        "$img" delete metadata && "$img" create metadata 64 || die "could not reset metadata; run Format again"
        echo "NOTE: formatting metadata failed; it is blank, the ROM formats it"
    fi
fi
sync
echo "Data of $rom ready."
