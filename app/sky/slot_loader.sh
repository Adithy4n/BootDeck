# Root, from the app: sh slot_loader.sh
# Installs the loader using the active boot slot itself as the source.
here=$(cd "$(dirname "$0")" && pwd)
die() { echo "STOP: $*"; exit 1; }
[ -z "$(getprop ro.boot.sky_loader)" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
build=$(sed -n 's/^build=${1:-\([Bv][0-9.]*\)}.*/\1/p' "$here/flash_loader.sh")
[ -n "$build" ] || die "cannot tell which loader build this is"
p=/dev/block/by-name/boot$(getprop ro.boot.slot_suffix)
slot=$here/slot_boot.img src=$here/src_boot.img
trap 'rm -f "$slot" "$src"' EXIT
rm -f "$slot" "$src"
echo "Reading $p..."
dd if="$p" of="$slot" bs=4M && cmp "$slot" "$p" || die "cannot read $p"
if grep -q "SKY LOADER $build" "$slot"; then echo "Loader $build is already installed; nothing written"; exit 0; fi
if grep -q "SKY LOADER" "$slot"; then
    "${SKYTOOL:-skytool}" unloader "$slot" "$src" >/dev/null 2>&1 && mv "$src" "$slot" ||
    die "an older loader is in the slot. Tap Remove loader or flash your stock boot.img, then install again"
fi
fit() { "${SKYTOOL:-skytool}" fit-boot "$@"; }
fit "$slot" "$src" "$(stat -c %s "$slot")" || die "cannot fit this boot to the slot"
BOOT=$src sh "$here/flash_loader.sh" "$build"
