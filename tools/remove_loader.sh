# Root, from the MAIN ROM: sh remove_loader.sh REMOVE [STOCK_BOOT]
# Needs no stock image if the loader is v0.2 or newer: the patcher kept what it changed beside the loader.
# Removes only the loader from the active boot slot. Keeps the current ramdisk (root), the test ROM and cust.
here=$(cd "$(dirname "$0")" && pwd)
die() { echo "STOP: $*"; exit 1; }
[ "$1" = REMOVE ] || die "usage: remove_loader.sh REMOVE [stock_boot.img]"
case $(getprop ro.product.device) in sky|pipa) ;; *) die "this phone is not sky or pipa" ;; esac
[ -z "$(getprop ro.boot.sky_loader)" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || { echo "STOP: skytool not found (set SKYTOOL)"; exit 1; }
dl=${SKY_DL:-/sdcard/Download}
p=${SKY_BOOT_DEV:-/dev/block/by-name/boot$(getprop ro.boot.slot_suffix)}
drop=${SKY_DROP:-/proc/sys/vm/drop_caches}
[ -r "$p" ] || die "cannot read $p"
grep -q "SKY LOADER" "$p" || { echo "The active slot has no loader: nothing to do"; exit 0; }

w=$(mktemp -d "${TMPDIR:-$here}/sky_unload.XXXXXX") || die "cannot make a work folder"
trap 'rm -rf "$w"' EXIT
dd if="$p" of="$w/slot.img" bs=4M && cmp "$w/slot.img" "$p" || die "cannot read $p"
unload() { "$SKYTOOL" unloader "$@"; }
found=
if unload "$w/slot.img" "$w/plain.img" >/dev/null 2>&1; then found="its own record"; else rm -f "$w/plain.img"; fi
[ -n "$found" ] || for f in "$2" "$dl/stock_boot.img" "$dl"/boot_before_*.img; do
    [ -f "$f" ] || continue
    rm -f "$w/plain.img"
    unload "$w/slot.img" "$f" "$w/plain.img" >/dev/null 2>&1 || continue
    found=$f
    break
done
[ -n "$found" ] || die "no stock boot with the running kernel; put it at $dl/stock_boot.img"
keep=$dl/boot_patched_saved.img
dd if="$p" of="$keep" bs=4M && cmp "$p" "$keep" || die "could not save the current boot"
flash() { dd if="$1" of="$p" bs=4M && sync && echo 3 > "$drop" && cmp "$1" "$p"; }
echo "Removing the loader (kernel taken from $found)"
if flash "$w/plain.img"; then
    echo "LOADER REMOVED. The patched boot is saved as $keep"
    exit 0
fi
flash "$keep" && die "write failed; the previous boot was put back"
die "boot write failed - DO NOT REBOOT"
