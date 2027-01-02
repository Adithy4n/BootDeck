# Run as root by the app: sh app.sh rom ZIP|FOLDER LIBDIR | loader - LIBDIR | kernel ZIP LIBDIR | erase - LIBDIR | format - LIBDIR | init FILE LIBDIR | unloader - LIBDIR | status-loader - LIBDIR | status-rom - LIBDIR | status-roms - LIBDIR | status-menu - LIBDIR | menu "SECONDS DEFAULT" LIBDIR | rename TITLE LIBDIR | once - LIBDIR | magisk-check ZIP|- LIBDIR | magisk ZIP|- LIBDIR | unmagisk ZIP|- LIBDIR | bootlog-get - LIBDIR | bootlog-on - LIBDIR | bootlog-off - LIBDIR
set -e
mode=$1; in=$2; lib=$3
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR=$here
img=$lib/libimgtool.so
export SKYTOOL=$lib/libskytool.so     # the tools the .sh files call
# SKY_ROM=NAME picks the dualbooted ROM, SKY_TITLE its name in the loader menu (new ROMs only)
. "$here/rom.sh"
die() { echo "STOP: $*"; exit 1; }
# skytool knows which phones this app was built for
dev=$("$SKYTOOL" device 2>&1) || die "${dev#STOP: }"

if [ "$mode" = status-loader ] || [ "$mode" = status-rom ] || [ "$mode" = status-roms ] || [ "$mode" = status-menu ]; then
    sh "$here/status.sh" "${mode#status-}"
    exit
fi

if [ "$mode" = bootlog-get ]; then
    sh "$here/bootlog.sh"
    exit
fi

if [ "$mode" = erase ]; then
    sh "$here/uninstall.sh" "$img" ERASE
    exit
fi

if [ "$mode" = wipe-cust ]; then
    sh "$here/wipe_cust.sh" WIPE
    exit
fi

# log every boot of the installed ROM, or stop it. The policy is there before the init that uses it, and goes after it
if [ "$mode" = bootlog-on ] || [ "$mode" = bootlog-off ]; then
    tag=$("$SKYTOOL" boot-log init) || exit 1
    if [ "$mode" = bootlog-on ]; then
        [ -f "$here/init-logging-$tag" ] || die "this app has no logging init for $tag"
        "$SKYTOOL" boot-log "$img" on
        sh "$here/change_init.sh" "$here/init-logging-$tag"
    else
        [ -f "$here/init-patched-$tag" ] || die "this app has no init for $tag"
        sh "$here/change_init.sh" "$here/init-patched-$tag"
        "$SKYTOOL" boot-log "$img" off
    fi
    exit
fi

# in: our Magisk zip, or "-" for the one built into the app
case $mode in magisk|unmagisk|magisk-check)
    [ "$in" != - ] || in=$here/lib/sky-magisk.zip     # where the app unpacks it
    what=${mode#magisk-}
    sh "$here/magisk.sh" "$in" "$what"
    exit ;;
esac

if [ "$mode" = once ]; then
    sh "$here/boot_once.sh" REBOOT
    exit
fi

# in: the new title
# in: "SECONDS DEFAULT"
if [ "$mode" = menu ]; then
    sh "$here/menu.sh" "${in% *}" "${in#* }"
    exit
fi

if [ "$mode" = rename ]; then
    sh "$here/rename.sh" "$in"
    exit
fi

if [ "$mode" = format ]; then
    sh "$here/format.sh" "$img" FORMAT
    exit
fi

if [ "$mode" = init ]; then
    sh "$here/change_init.sh" "$in"
    exit
fi

if [ "$mode" = unloader ]; then
    sh "$here/remove_loader.sh" REMOVE
    exit
fi

if [ "$mode" = loader ]; then
    sh "$here/slot_loader.sh"
    exit
fi

if [ "$mode" = kernel ]; then
    export SKY_MERGE_DT="$lib/libmergedt_$dev.so"
    "$SKYTOOL" kernel-flash --yes "$in" "$here/kernel_work" "$img" "$lib/liblpunpack.so" "$lib/liblpmake.so"
    exit
fi

# The app passes the OTA zip itself: files next to it are NOT used.
# By hand a FOLDER also works: one OTA zip, and optionally init-patched-<tag>,
# boot.img, vendor_boot.img, dtbo.img and rom.conf (skytool rom-dtb).
if [ -f "$in" ]; then
    ota=$in
    in=$here/no_extras
    rm -rf "$in"; mkdir -p "$in"
else
    set -- "$in"/*.zip
    [ $# = 1 ] && [ -f "$1" ] || die "the folder needs exactly one OTA zip"
    ota=$1
fi
# boot, vendor_boot and dtbo are extracted and patched in RAM (tmpfs); vendor.img stays on /data
ram=$here/ram; work=$here/work
pre=$ram/pre; stage=$ram/stage
umount "$ram" 2>/dev/null || :     # left mounted by a run that was killed
rm -rf "$ram" "$work"; mkdir -p "$ram" "$work"
trap 'rm -rf "$work"; umount "$ram" 2>/dev/null || :; rm -rf "$ram"' EXIT
mount -t tmpfs -o size=1g,mode=700 tmpfs "$ram" || die "cannot make the RAM folder"
# boot files and the ROM's device tree first: if they cannot be used, nothing is deleted
[ ! -f "$in/rom.conf" ] || "$SKYTOOL" rom-dtb conf "$in/rom.conf"
echo "Reading the ROM's boot files into RAM..."
mkdir -p "$pre" "$stage"
"$lib/libripper.so" --aera --strict -t "$(nproc)" -o "$pre" -p boot,vendor_boot,dtbo "$ota"
# the build ID in the ROM's boot ramdisk picks the init: init-patched-<tag>, else a plain init-patched
tag=$("$SKYTOOL" pick-init "$ota" "$pre/boot.img" "$pre/vendor_boot.img") || die "cannot tell which init this ROM needs"
# your file in the folder first, then the one built into the app, then a plain init-patched
if [ -f "$in/init-patched-$tag" ]; then
    init=$in/init-patched-$tag
    echo "Init: $tag (from the folder)"
elif [ -f "$here/init-patched-$tag" ]; then
    init=$here/init-patched-$tag
    echo "Init: $tag (built into the app)"
else
    init=$in/init-patched
    [ -f "$init" ] || die "this app has no init for $tag"
    echo "WARNING: using init-patched. This ROM needs the $tag build; the file's version is not checked."
fi
grep -q "sky: device setup failed" "$init" || die "$init is not the sky init"

"$SKYTOOL" rom-dtb prepare "$pre" "$in" "$lib/libmergedt_$dev.so"
build=$("$SKYTOOL" build-id "$ota" "$pre/boot.img" "$pre/vendor_boot.img") || die "cannot read the ROM's build ID"
"$SKYTOOL" patch-ramdisk "$pre/boot.img" "$init" "$stage/boot.img" "$build"
"$SKYTOOL" strip-bootconfig "$pre/vendor_boot.img" "$stage/vendor_boot.img"
# moved, not copied: nothing reads these from $pre afterwards
mv "$pre/dtbo.img" "$pre/rom.dtb" "$pre/main.drop" "$stage/"
"$SKYTOOL" trim-dt --boot "$stage/boot.img"
"$SKYTOOL" check "$stage/boot.img"
"$SKYTOOL" cfg new "$here/boot.cfg" "${SKY_TITLE:-$rom}" "$stage/boot.cfg"
"$SKYTOOL" sums "$stage/boot.img" "$stage/vendor_boot.img" >> "$stage/boot.cfg"
"$SKYTOOL" rom-dtb cfg "$stage/boot.cfg" "$pre"
# room on cust and in the menu, while nothing has been deleted yet
sh "$here/push_cust.sh" "$stage" check

# wipes this ROM's old super, then writes the new one with its patched vendor
SKY_HERE=$here SKY_HAVE_BOOT=1 "$SKYTOOL" sky-rip "$ota" "$work" "$lib/libripper.so" "$img"

mkdir -p /data/gsi/test/$rom /metadata/gsi/test/$rom
# skytool sky-rip has already wiped the old test super and written the new one: do not delete it here
sh "$here/space.sh" 0 "$in"
# existing test data is kept (dirty flash): create and write never overwrite
# a first install has no data yet, and none supplied in the folder
first=1
ls /data/gsi/test/$rom/userdata_sky.img* /data/gsi/test/$rom/metadata.img* >/dev/null 2>&1 && first=
[ -f "$in/userdata_sky.img" ] || [ -f "$in/metadata.img" ] && first=
for spec in userdata_sky:$data_mib metadata:64 misc:4; do
    n=${spec%:*}
    if [ -f "$in/$n.img" ]; then out=$("$img" write "$n" "$in/$n.img" 2>&1) && rc=0 || rc=$?
    else out=$("$img" create "$n" "${spec#*:}" 2>&1) && rc=0 || rc=$?; fi
    case $out in *"image exists"*) echo "$n: kept" ;; *) echo "$n: $out"; [ $rc = 0 ] || die "$n failed" ;; esac
done
echo "Copying boot files to cust..."
sh "$here/push_cust.sh" "$stage"
if [ -n "$first" ]; then
    echo "First install: preparing the test data..."
    sh "$here/format.sh" "$img" FIRST
fi
