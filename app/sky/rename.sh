#!/system/bin/sh
# Root, from the MAIN ROM: [SKY_ROM=NAME] sh rename.sh TITLE
# Changes only the name the loader's menu shows (loader v0.2 and newer) and the app lists. Files and folders keep theirs.
die() { echo "STOP: $*"; exit 1; }
. "$(dirname "$0")/rom.sh"     # sets rom and romdir from SKY_ROM
[ -n "$1" ] || die "usage: rename.sh TITLE"
case $(getprop ro.product.device) in sky|pipa) ;; *) die "this phone is not sky or pipa" ;; esac
[ -z "$(getprop ro.boot.sky_loader)" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || die "skytool not found (set SKYTOOL)"
c=${SKY_CUST:-/mnt/cust}
mkdir -p "$c"
mount -t ext4 "${SKY_CUST_DEV:-/dev/block/by-name/cust}" "$c" || die "cannot mount cust"
trap 'rm -f "$cfg.new"; sync; umount "$c"' EXIT
cfg=$c/multiboot/boot.cfg
"$SKYTOOL" cfg rename "$cfg" "$1" "$cfg.new" || die "the name was not changed"
sync
mv "$cfg.new" "$cfg" || die "the name was not changed"
echo "Renamed to $1."
