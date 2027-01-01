#!/system/bin/sh
# Root, from the MAIN ROM: sh menu.sh SECONDS DEFAULT
# How long the loader's menu waits (0 = until a button) and which entry it starts then (main, or a ROM's name).
# Changes only these lines of boot.cfg on cust. Flash ROM keeps them.
die() { echo "STOP: $*"; exit 1; }
[ $# = 2 ] || die "usage: menu.sh SECONDS DEFAULT"
case $(getprop ro.product.device) in sky|pipa) ;; *) die "this phone is not sky or pipa" ;; esac
[ -z "$(getprop ro.boot.sky_loader)" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || die "skytool not found (set SKYTOOL)"
c=${SKY_CUST:-/mnt/cust}
mkdir -p "$c"
mount -t ext4 "${SKY_CUST_DEV:-/dev/block/by-name/cust}" "$c" || die "cannot mount cust"
trap 'rm -f "$cfg.new"; sync; umount "$c"' EXIT
cfg=$c/multiboot/boot.cfg
[ -f "$cfg" ] || die "no ROM is installed"
"$SKYTOOL" cfg menu "$cfg" "$1" "$2" "$cfg.new" || die "the menu was not changed"
sync
mv "$cfg.new" "$cfg" || die "the menu was not changed"
if [ "$1" = 0 ]; then echo "The menu now waits for a button."; else echo "The menu now starts $2 after $1 s."; fi
