#!/system/bin/sh
# Root, from the MAIN ROM: [SKY_ROM=NAME] sh boot_once.sh REBOOT
# Restarts straight into that ROM, this one time: no menu, no countdown. The restart after it is a normal one.
# Hold Volume Up while the loader starts to get the main ROM instead.
# The loader never writes to storage, so it cannot delete the note this leaves on cust. The note holds times of the
# PMIC's clock instead and is dead after WINDOW seconds. So a ROM that crashes inside them is started again. No phone result is recorded.
WINDOW=90
die() { echo "STOP: $*"; exit 1; }
. "$(dirname "$0")/rom.sh"     # sets rom and romdir from SKY_ROM
[ "$1" = REBOOT ] || die "usage: boot_once.sh REBOOT"
case $(getprop ro.product.device) in sky|pipa) ;; *) die "this phone is not sky or pipa" ;; esac
[ -z "$(getprop ro.boot.sky_loader)" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || die "skytool not found (set SKYTOOL)"
p=${SKY_BOOT_DEV:-/dev/block/by-name/boot$(getprop ro.boot.slot_suffix)}
tag=$(grep -ao "SKY LOADER [Bv][0-9.]*" "$p" | head -n 1)
case ${tag##* } in '') die "the loader is not installed" ;; B*|v0.1) die "this needs a newer loader: install it from the app. Installed: ${tag##* }" ;; esac
# the clock as the loader reads it: seconds since the PMIC got power
rtc=${SKY_RTC:-/sys/class/rtc/rtc0}
grep -q pm8xxx "$rtc/name" || die "rtc0 is not the PMIC's clock"
now=$(cat "$rtc/since_epoch") || die "cannot read the clock"
case $now in ''|*[!0123456789]*) die "cannot read the clock" ;; esac
c=${SKY_CUST:-/mnt/cust}
mkdir -p "$c"
mount -t ext4 "${SKY_CUST_DEV:-/dev/block/by-name/cust}" "$c" || die "cannot mount cust"
note() {
    "$SKYTOOL" cfg list "$c/multiboot/boot.cfg" | grep -q "^$rom " || { echo "STOP: $rom is not in boot.cfg"; return 1; }
    echo "SKYONCE2 $rom $now $((now + WINDOW))" > "$c/multiboot/once.new" && sync && mv "$c/multiboot/once.new" "$c/multiboot/once"
}
note && ok=1 || ok=
sync
umount "$c" || die "cannot unmount cust; not restarting"
[ -n "$ok" ] || die "nothing was changed"
echo "Restarting into $rom once"
${SKY_REBOOT:-reboot}
