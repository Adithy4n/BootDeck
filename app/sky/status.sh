# Read-only checks for the app: sh status.sh loader | rom | roms | menu. The first line is the short answer.
# roms: NAME TITLE of every dualbooted ROM, one a line; "? NAME" has images in /data but no entry in boot.cfg.
here=$(cd "$(dirname "$0")" && pwd)
. "$here/rom.sh"     # sets rom and romdir from SKY_ROM
if [ "$1" = loader ]; then
    p=/dev/block/by-name/boot$(getprop ro.boot.slot_suffix)
    [ -r "$p" ] || { echo "STOP: cannot read $p"; exit 1; }
    tag=$(grep -ao "SKY LOADER [Bv][0-9.]*" "$p" | head -n 1)
    if [ -n "$tag" ]; then echo "Installed (${tag##* })"; else echo "Not installed"; fi
    echo "Checked: $p"
    run=$(getprop ro.boot.sky_loader)
    if [ -n "$run" ]; then echo "Running now: test boot '$run'"; else echo "Running now: main ROM"; fi
    exit 0
fi

# menu: SECONDS DEFAULT (0 = the menu waits), then the ROMs as NAME TITLE
if [ "$1" = roms ] || [ "$1" = menu ]; then
    c=$here/cust_ro
    mkdir -p "$c"
    mount -o ro -t ext4 /dev/block/by-name/cust "$c" 2>/dev/null || mount -t ext4 /dev/block/by-name/cust "$c" || { echo "STOP: cannot read cust"; exit 1; }
    trap 'umount "$c"; rmdir "$c" 2>/dev/null' EXIT
    if [ "$1" = menu ]; then
        [ -f "$c/multiboot/boot.cfg" ] || { echo "STOP: no ROM is installed"; exit 1; }
        "${SKYTOOL:-skytool}" cfg menu "$c/multiboot/boot.cfg" && "${SKYTOOL:-skytool}" cfg list "$c/multiboot/boot.cfg"
        exit
    fi
    list=
    [ ! -f "$c/multiboot/boot.cfg" ] || list=$("${SKYTOOL:-skytool}" cfg list "$c/multiboot/boot.cfg") || list=
    [ -z "$list" ] || echo "$list"
    for d in /data/gsi/test/*/; do
        n=$(basename "$d")
        ls "$d"*.img* >/dev/null 2>&1 || continue
        echo "$list" | grep -q "^$n " || echo "? $n"
    done
    exit 0
fi

found=0; missing=0; report=
note() {    # NAME OK(0/1)
    if [ "$2" = 0 ]; then found=$((found + 1)); report="$report$1: present
"; else missing=$((missing + 1)); report="$report$1: MISSING
"; fi
}
for n in super userdata_sky metadata misc; do
    ls /data/gsi/test/$rom/$n.img* >/dev/null 2>&1; note "test $n" $?
done
c=$here/cust_ro
mkdir -p "$c"
if mount -o ro -t ext4 /dev/block/by-name/cust "$c" 2>/dev/null || mount -t ext4 /dev/block/by-name/cust "$c" 2>/dev/null; then
    trap 'umount "$c"; rmdir "$c" 2>/dev/null' EXIT
    for n in boot vendor_boot dtbo; do [ -f "$c/roms/$romdir/$n.img" ]; note "cust $n" $?; done
    grep -q "^entry $rom$" "$c/multiboot/boot.cfg" 2>/dev/null; note "boot.cfg entry" $?
    if grep -q "^[[:space:]]*dtb " "$c/multiboot/boot.cfg" 2>/dev/null; then
        [ -f "$c/roms/$romdir/rom.dtb" ] && [ -f "$c/roms/$romdir/main.drop" ]; note "device tree (the ROM's own)" $?
    else
        report="${report}device tree: the main ROM's
"
    fi
    if [ -f "$c/roms/$romdir/boot.img" ]; then
        "${SKYTOOL:-skytool}" check "$c/roms/$romdir/boot.img" >/dev/null 2>&1; note "patched init" $?
    fi
else
    echo "Unknown (cannot read cust)"; printf '%s' "$report"; exit 1
fi
if [ $found = 0 ]; then echo "Not installed"
elif [ $missing = 0 ]; then echo "Installed"
else echo "Incomplete"; fi
printf '%s' "$report"
echo "This checks that the files are there, not that the ROM boots."
