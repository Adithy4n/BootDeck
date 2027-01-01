#!/data/data/com.termux/files/usr/bin/bash
# Owner runs in Termux (root needed): bash flash_loader.sh [BUILD]   (default v0.14)
# Patches ~/boot.img (unpatched) into a temp file and flashes it to the active boot slot.
# The patcher and its loader are inside skytool (SKYTOOL=path, or skytool on PATH). The backup stays in Download.

build=${1:-v0.14}
case $build in B[0-9][0-9]|v[0-9].[0-9]|v[0-9].[0-9][0-9]) ;; *) echo "usage: flash_loader.sh [v0.14]"; exit 1 ;; esac
low=$(echo "$build" | tr B b)
f="${TMPDIR:-$PREFIX/tmp}/boot_$low.img"

rm -f "$f"
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || { echo "STOP: skytool not found (set SKYTOOL)"; exit 1; }
"$SKYTOOL" patch-boot "${BOOT:-$HOME/boot.img}" "$f" || { rm -f "$f"; echo "STOP: patching failed"; exit 1; }

su -c "sh -s '$f' $build $low" <<'EOF'
f=$1
p=/dev/block/by-name/boot$(getprop ro.boot.slot_suffix)
b=/sdcard/Download/boot_before_$3.img
dev=$(getprop ro.product.device)
case $dev in sky|pipa) ;; *) echo "STOP: this phone is not sky or pipa"; exit 1 ;; esac
[ -z "$(getprop ro.boot.sky_loader)" ] || { echo "STOP: you are in the test boot; reboot to the main ROM (Volume Up)"; exit 1; }
size=$(blockdev --getsize64 $p) || { echo "STOP: cannot read $p"; exit 1; }

echo "target: $p"
grep -q "SKY LOADER $2" "$f" || { echo "STOP: image is missing or not $2"; exit 1; }
# the loaders use fixed addresses: the wrong one must never reach a phone
for=$(grep -ao "LOADER FOR [A-Z]*" "$f" | head -n 1 | tr A-Z a-z)
for=${for##* }; for=${for:-sky}     # sky's loader has no mark
[ $for = "$dev" ] || { echo "STOP: this boot image got the loader for $for, but the phone is $dev"; exit 1; }
[ "$(stat -c %s "$f")" = "$size" ] || { echo "STOP: size differs"; exit 1; }
# the backup must be what is in the slot NOW: a failed flash puts it back. An older one is kept, renamed.
if [ -f $b ] && ! cmp -s $b $p; then
    old=${b%.img}_old_$(date +%Y%m%d%H%M%S).img
    [ ! -e "$old" ] && mv $b "$old" || { echo "STOP: cannot set aside the old backup $b"; exit 1; }
    echo "older backup kept as $old"
fi
if [ ! -f $b ]; then
    dd if=$p of=$b bs=4M && sync || { echo "STOP: backup failed"; rm -f $b; exit 1; }
    cmp $b $p || { echo "STOP: backup failed: it differs from $p"; rm -f $b; exit 1; }
fi

flash() { dd if="$1" of=$p bs=4M && sync && echo 3 > /proc/sys/vm/drop_caches && cmp "$1" $p; }

if flash "$f"; then
    echo "FLASH OK"
    rm -f "$f"
else
    echo "FLASH FAILED - restoring $b"
    flash $b && echo "RESTORED from backup" || echo "RESTORE FAILED - DO NOT REBOOT"
    exit 1
fi
EOF
