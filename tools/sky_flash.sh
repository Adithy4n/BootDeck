#!/data/data/com.termux/files/usr/bin/bash
# Owner runs in Termux (root, clang, and skytool on PATH or in SKYTOOL):
#   bash tools/sky_flash.sh DIR [check]        test set from DIR: boot.img, vendor_boot.img, dtbo.img (unpatched)
#   bash tools/sky_flash.sh current [check]    test set = copies of the running ROM, read from the active slot
#   bash tools/sky_flash.sh unpatch [check] [STOCK_BOOT]    remove the loader from the active boot slot
# The first two copy the test set to cust (entry rom), then put the loader in the active boot slot.
# "check" builds and verifies everything, and writes nothing to the phone.
# Files equal to the running ROM's are copied as they are. Files of another ROM need DIR/init-patched;
# its boot gets that init and its vendor_boot loses init_fatal_reboot_target. Every set gets its own tree.
# Super images are not written here (the app's Flash ROM checks and patches them).
set -e
usage() { echo "usage: sky_flash.sh DIR|current [check]  or  sky_flash.sh unpatch [check] [STOCK_BOOT]"; exit 1; }
what=$1 mode= stock= in=
if [ "$what" = unpatch ]; then
    shift
    if [ "${1:-}" = check ]; then mode=check; shift; fi
    [ $# -le 1 ] || usage
    stock=${1:-}
    [ -z "$stock" ] || [ -f "$stock" ] || usage
else
    case "$#:$2" in 1:|2:check) ;; *) usage ;; esac
    mode=$2
    if [ "$what" != current ]; then
        [ -n "$what" ] && [ -d "$what" ] || usage
        in=$(cd "$what" && pwd)
    fi
fi
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/tools/rom.sh"     # sets rom and romdir from SKY_ROM
w=$HOME/sky_flash_work
die() { echo "STOP: $*"; exit 1; }
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || die "skytool not found (set SKYTOOL)"
export SKYTOOL     # flash_loader.sh uses it too

[ -z "$in" ] || for f in boot vendor_boot dtbo; do [ -f "$in/$f.img" ] || die "missing $in/$f.img"; done
dev=$(su -c 'getprop ro.product.device')
case $dev in sky|pipa) ;; *) die "this phone is not sky or pipa (or no root)" ;; esac
[ -z "$(su -c 'getprop ro.boot.sky_loader')" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
stub=$repo/devices/$dev/stub.bin     # not in the repo: loader/build_stub.sh makes it
[ -f "$stub" ] || { echo "STOP: no loader in $stub: run loader/build_stub.sh on a PC first"; exit 1; }
cur=$(grep -ao 'SKY LOADER [Bv][0-9.]*[0-9]' "$stub" | head -n 1 | cut -d' ' -f3)
[ -n "$cur" ] || die "no loader build found in $stub"
new=$(sed -n 's/^#define BUILD[[:space:]]*"\([Bv][0-9.]*[0-9]\)".*/\1/p' "$repo/loader/stub.c" 2>/dev/null)
[ "$what" = unpatch ] || [ -z "$new" ] || [ "$new" = "$cur" ] ||
    echo "WARNING: the source is $new but devices/$dev holds $cur. Run Build loader (NDK) first to get $new."
rm -rf "$w"; mkdir -p "$w/stage" "$w/pre"
trap 'rm -rf "$w"' EXIT

echo "Reading the phone (read only)..."
su -c "sh -s '$w'" <<'EOF' || die "cannot read the active slot"
set -e
w=$1
s=$(getprop ro.boot.slot_suffix)
for p in boot vendor_boot dtbo; do dd if=/dev/block/by-name/$p$s of="$w/slot_$p.img" bs=4M 2>/dev/null; done
# pipa has no bootconfig: ABL's values are on the command line
{ [ ! -e /proc/bootconfig ] || cat /proc/bootconfig; echo; tr ' ' '\n' < /proc/cmdline; } > "$w/bootconfig"
cat /sys/firmware/fdt > "$w/fdt"
chmod 644 "$w"/slot_*.img "$w/bootconfig" "$w/fdt"
EOF

# loader must be patched from the MAIN ROM's boot; "same" = DIR holds the running ROM's files
u32() { od -An -tu4 -j"$2" -N4 "$1" | tr -d ' '; }
# same_boot STOCK SLOT: the loader changes only the first 64 kernel bytes and appends
# have FILE FROM LEN: how many of those bytes the file holds
have() { n=$(($(stat -c %s "$1") - $2)); [ $n -lt "$3" ] || n=$3; [ $n -gt 0 ] || n=0; echo $n; }
same_boot() {
    [ "$(head -c 8 "$2")" = 'ANDROID!' ] && [ "$(stat -c %s "$2")" -ge 4096 ] || return 1
    k=$(u32 "$1" 8) r=$(u32 "$1" 12) k2=$(u32 "$2" 8) r2=$(u32 "$2" 12)
    s=$((4096 + (k + 4095) / 4096 * 4096)) s2=$((4096 + (k2 + 4095) / 4096 * 4096))
    n=$(have "$1" 4160 $((k - 64)))
    [ "$n" = "$(have "$2" 4160 $((k - 64)))" ] && cmp -s -i 4160 -n "$n" "$1" "$2" || return 1
    n=$(have "$1" $s "$r")
    [ "$n" = "$(have "$2" $s2 "$r2")" ] && { [ "$n" = 0 ] || cmp -s -i $s:$s2 -n "$n" "$1" "$2"; }
}
# same_data FILE SLOT: SLOT starts with all of FILE
same_data() { [ -s "$1" ] && cmp -s -n "$(stat -c %s "$1")" "$1" "$2"; }
# $w/unpatched.img = the active slot without its loader, using a stock boot with the same kernel
unload() {
    rm -f "$w/unpatched.img"
    # v0.2 and newer: the loader carries what it replaced
    "$SKYTOOL" unloader "$w/slot_boot.img" "$w/unpatched.img" >/dev/null 2>&1 && return 0
    su -c "sh -s '$w'" <<'EOF'
for f in /sdcard/Download/stock_boot.img /sdcard/Download/boot_before_*.img; do
    [ -f "$f" ] && cp "$f" "$1/"
done
chmod 644 "$1"/stock_boot.img "$1"/boot_before_*.img 2>/dev/null
true
EOF
    for f in "$stock" ${in:+"$in/boot.img"} "$HOME/boot.img" "$w/stock_boot.img" "$w"/boot_before_*.img; do
        [ -f "$f" ] || continue
        rm -f "$w/unpatched.img"
        "$SKYTOOL" unloader "$w/slot_boot.img" "$f" "$w/unpatched.img" >/dev/null 2>&1 || continue
        return 0
    done
    die "no stock boot with the running kernel; put it at /sdcard/Download/stock_boot.img"
}

# plain = the running boot without the loader
plain=$w/slot_boot.img
installed=
! grep -q "SKY LOADER $cur" "$w/slot_boot.img" || installed=1
if grep -q "SKY LOADER" "$w/slot_boot.img"; then
    if [ -z "$installed" ] || [ "$what" = unpatch ] || [ "$what" = current ]; then
        unload
        plain=$w/unpatched.img
    fi
elif [ "$what" = unpatch ]; then
    echo "The active slot has no loader: nothing to do"; exit 0
fi

if [ "$what" = unpatch ]; then
    if [ "$mode" = check ]; then echo "CHECK OK: the loader can be removed; nothing was written"; exit 0; fi
    echo "This removes the loader from the active boot slot. The files on cust stay."
    printf 'Type UNPATCH to continue: '
    read -r answer || answer=
    [ "$answer" = UNPATCH ] || die "cancelled, nothing written"
    su -c "sh -s '$plain'" <<'EOF' || die "unpatch failed (see above)"
new=$1
p=/dev/block/by-name/boot$(getprop ro.boot.slot_suffix)
keep=/sdcard/Download/boot_patched_saved.img
[ "$(stat -c %s "$new")" = "$(blockdev --getsize64 $p)" ] || { echo "STOP: size differs"; exit 1; }
dd if=$p of=$keep bs=4M && cmp $p $keep || { echo "STOP: could not save the current boot"; exit 1; }
flash() { dd if="$1" of=$p bs=4M && sync && echo 3 > /proc/sys/vm/drop_caches && cmp "$1" $p; }
flash "$new" && exit 0
echo "FLASH FAILED - restoring"
flash $keep && echo "RESTORED from backup" || echo "RESTORE FAILED - DO NOT REBOOT"
exit 1
EOF
    echo "LOADER REMOVED. The patched boot is saved as Download/boot_patched_saved.img."
    exit 0
fi

if [ "$what" = current ]; then
    in=$w/current; mkdir "$in"
    cp "$plain" "$in/boot.img"
    cp "$w/slot_vendor_boot.img" "$in/vendor_boot.img"
    cp "$w/slot_dtbo.img" "$in/dtbo.img"
fi

! grep -q "SKY LOADER" "$in/boot.img" || die "$in/boot.img is already patched; use the unpatched one"
[ "$(head -c 8 "$in/boot.img")" = 'ANDROID!' ] || die "$in/boot.img is not a boot image"
[ "$(head -c 8 "$in/vendor_boot.img")" = VNDRBOOT ] || die "$in/vendor_boot.img is not a vendor_boot image"
[ "$(head -c 4 "$in/dtbo.img" | od -An -tx1 | tr -d ' ')" = d7b7ab1e ] || die "$in/dtbo.img is not a dtbo image"

differs=
same_boot "$in/boot.img" "$w/slot_boot.img" || differs=" boot"
for p in vendor_boot dtbo; do
    same_data "$in/$p.img" "$w/slot_$p.img" || differs="$differs $p"
done

# where the loader comes from: nothing to do if this build is already installed
src=
if [ -n "$installed" ]; then
    echo "Loader: $cur is already installed"
else
    src=$plain
fi
if [ -n "$src" ]; then
    # a smaller stock image, or vbmeta right after the contents, needs fitting first
    "$SKYTOOL" fit-boot "$src" "$w/src.img" "$(stat -c %s "$w/slot_boot.img")" || die "cannot fit the main boot to the slot"
    src=$w/src.img
    "$SKYTOOL" patch-boot "$src" "$w/loader_test.img" >/dev/null || die "the loader patcher refused the main boot"
    # skytool carries its own copy of the loader: it must be the one in devices/
    grep -q "SKY LOADER $cur" "$w/loader_test.img" || die "skytool holds another loader build than $cur; rebuild it"
    echo "Loader: $cur will be installed"
fi

# every test set, stock copies too, boots with its own device tree
merge=${SKY_MERGE_DT:-}
if [ -z "$merge" ]; then
    L=$repo/third_party/libfdt
    merge=$w/merge_dt
    ${CC:-clang} -w -I"$repo/loader" -I"$repo/devices/$dev" -I"$L" "$repo/tools/merge_dt.c" "$repo/loader/merge.c" "$repo/loader/prepare.c" \
        "$L"/fdt.c "$L"/fdt_ro.c "$L"/fdt_rw.c "$L"/fdt_wip.c "$L"/fdt_sw.c "$L"/fdt_overlay.c \
        "$L"/fdt_strerror.c -o "$merge" || die "could not build merge_dt (pkg install clang)"
fi
[ "${SKY_ABL_HW:-}" != 1 ] || [ -z "$differs" ] || die "SKY_ABL_HW is for stock copies only"
"$SKYTOOL" rom-dtb prepare "$w/pre" "$in" "$merge" --ref-boot "$w/slot_boot.img" \
    --ref-vendor-boot "$w/slot_vendor_boot.img" --ref-dtbo "$w/slot_dtbo.img" --bootconfig "$w/bootconfig" --fdt "$w/fdt"
# prepare() copies in only what DIR holds: all three
if [ -z "$differs" ]; then
    echo "Test set: stock copies of the running ROM (no patch needed)"
    cp "$w/pre/boot.img" "$w/pre/vendor_boot.img" "$w/stage/"
else
    echo "Test set: another ROM (differs from the running one:$differs)"
    [ -f "$in/init-patched" ] || die "another ROM needs $in/init-patched, built for its Android version"
    grep -q "sky: device setup failed" "$in/init-patched" || die "$in/init-patched is not the sky init"
    "$SKYTOOL" patch-ramdisk "$w/pre/boot.img" "$in/init-patched" "$w/stage/boot.img"
    "$SKYTOOL" strip-bootconfig "$w/pre/vendor_boot.img" "$w/stage/vendor_boot.img"
    "$SKYTOOL" ramdisk-has "$w/stage/boot.img" "sky: device setup failed" || die "boot.img does not have the patched init"
fi
"$SKYTOOL" trim-dt --boot "$w/stage/boot.img"
cp "$w/pre/dtbo.img" "$w/pre/rom.dtb" "$w/pre/main.drop" "$w/stage/"
"$SKYTOOL" cfg new "$repo/config/boot.cfg" "${SKY_TITLE:-$rom}" "$w/stage/boot.cfg"
"$SKYTOOL" sums "$w/stage/boot.img" "$w/stage/vendor_boot.img" >> "$w/stage/boot.cfg"
"$SKYTOOL" rom-dtb cfg "$w/stage/boot.cfg" "$w/pre"
[ -z "$differs" ] || su -c "ls /data/gsi/test/$rom/super.img* >/dev/null 2>&1" ||
    echo "WARNING: no test super in /data/gsi/test/$rom. $rom will not boot until it is installed."

if [ "$mode" = check ]; then echo "CHECK OK: nothing was written to the phone"; exit 0; fi

echo "This DELETES the old boot files of $rom and the logs on cust, copies the new ones${src:+, and flashes loader $cur to the active boot slot}."
printf 'Type FLASH to continue: '
read -r answer || answer=
[ "$answer" = FLASH ] || die "cancelled, nothing written"

su -c "SKY_ROM=$rom SKYTOOL='$SKYTOOL' sh '$repo/tools/push_cust.sh' '$w/stage'" || die "copying to cust failed; the loader was not touched"
if [ -n "$src" ]; then
    BOOT=$src bash "$repo/tools/flash_loader.sh" "$cur"
fi
echo "ALL DONE. Reboot, tap Volume Down to pick $rom, tap Power."
