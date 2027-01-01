# Swap ONLY the init in the test boot.img on cust. From the MAIN ROM, Termux or root:
#   sh change_init.sh INIT [check]        (SKYTOOL=path, or skytool on PATH)
# Writes boot.img and boot.cfg (sum_ramdisk) on cust. No partition, super or test data is touched.
here=$(cd "$(dirname "$0")" && pwd)
. "$(dirname "$0")/rom.sh"     # sets rom and romdir from SKY_ROM
die() { echo "STOP: $*"; exit 1; }
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || { echo "STOP: skytool not found (set SKYTOOL)"; exit 1; }
init=$1 mode=$2
{ [ -n "$init" ] && [ -f "$init" ]; } || die "usage: change_init.sh INIT [check]"
case $mode in ''|check) ;; *) die "usage: change_init.sh INIT [check]" ;; esac
cust=${SKY_CUST:-/mnt/cust}
dev=${SKY_CUST_DEV:-/dev/block/by-name/cust}
# run a shell script from stdin as root
asroot() { if [ "$(id -u)" = 0 ] || [ -n "$SKY_NO_SU" ]; then sh -s; else su -c sh; fi; }
q() { printf "'%s'" "$(printf %s "$1" | sed "s/'/'\\\\''/g")"; }

case $(echo 'getprop ro.product.device' | asroot) in sky|pipa) ;; *) die "this phone is not sky or pipa (or no root)" ;; esac
[ -z "$(echo 'getprop ro.boot.sky_loader' | asroot)" ] || die "you are in the test boot; reboot to the main ROM (Volume Up)"
grep -q "sky: device setup failed" "$init" || die "$init is not the sky init"

w=$(mktemp -d "${TMPDIR:-$HOME}/sky_init.XXXXXX") || die "cannot make a work folder"
trap 'rm -rf "$w"' EXIT
: > "$w/boot.img"; : > "$w/boot.cfg"
asroot <<END || die "cannot read the test set from cust (flash the ROM once first)"
set -e
mkdir -p $(q "$cust")
mount -o ro -t ext4 $(q "$dev") $(q "$cust")
trap 'umount $(q "$cust")' EXIT
cat $(q "$cust")/roms/$romdir/boot.img > $(q "$w/boot.img")
cat $(q "$cust")/multiboot/boot.cfg > $(q "$w/boot.cfg")
END

"$SKYTOOL" change-init "$w" "$init" || die "nothing was written"
[ "$mode" != check ] || { echo "CHECK OK: nothing was written"; exit 0; }

# new files first; a stop between the two renames only makes the sum differ, so the main ROM boots
asroot <<END || die "writing to cust failed; if rom now boots the main ROM, run this again"
set -e
mount -t ext4 $(q "$dev") $(q "$cust")
c=$(q "$cust")
trap 'rm -f \$c/roms/$romdir/boot.img.new \$c/multiboot/boot.cfg.new; sync; umount \$c' EXIT
cp $(q "$w/new.img") \$c/roms/$romdir/boot.img.new
cp $(q "$w/new.cfg") \$c/multiboot/boot.cfg.new
cmp $(q "$w/new.img") \$c/roms/$romdir/boot.img.new
cmp $(q "$w/new.cfg") \$c/multiboot/boot.cfg.new
sync
mv \$c/roms/$romdir/boot.img.new \$c/roms/$romdir/boot.img
mv \$c/multiboot/boot.cfg.new \$c/multiboot/boot.cfg
END
echo "INIT CHANGED. Reboot and pick $rom."
