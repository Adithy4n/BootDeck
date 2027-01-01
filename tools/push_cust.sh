#!/system/bin/sh
# Owner runs, as root: su -c "SKYTOOL=path sh push_cust.sh DIR"     (SKY_ROM=NAME: which ROM, default rom)
# DIR holds boot.cfg, unpatched boot.img, vendor_boot.img, dtbo.img, and the ROM's own tree
# (rom.dtb) with main.drop. Writes only to cust. Starts fresh for this ROM: its folder in /roms and the logs go before
# copying. "check" only says whether it would fit: nothing on cust changes. Other ROMs keep their files and their entries in boot.cfg. Nothing else on cust is touched.
set -e
d=$1
[ -n "$d" ] || { echo "usage: push_cust.sh DIR [check]"; exit 1; }
. "$(dirname "$0")/rom.sh"     # sets rom and romdir from SKY_ROM
[ -n "${SKYTOOL:-}" ] || SKYTOOL=$(command -v skytool) || { echo "STOP: skytool not found (set SKYTOOL)"; exit 1; }
for f in boot.cfg boot.img vendor_boot.img dtbo.img rom.dtb main.drop; do
	[ -f "$d/$f" ] || { echo "missing $d/$f"; exit 1; }
done
if grep -q "SKY LOADER" "$d/boot.img"; then echo "boot.img is already patched"; exit 1; fi
mkdir -p /mnt/cust
mount -t ext4 /dev/block/by-name/cust /mnt/cust
trap 'sync; umount /mnt/cust' EXIT
cfg=/mnt/cust/multiboot/boot.cfg
to=/mnt/cust/roms/$romdir
# everything that can be refused comes first: room (this ROM's old folder is deleted below) and the new boot.cfg
kib() { if [ -e "$1" ]; then du -sk "$1" | cut -f1; else echo 0; fi; }
need=$(($(kib "$d") + 1024)) free=$(($(df -Pk /mnt/cust | awk 'END{print $4}') + $(kib "$to")))
[ "$free" -ge "$need" ] || { echo "STOP: cust has $((free / 1024)) MiB for this ROM; it needs $((need / 1024)) MiB"; exit 1; }
# a boot.cfg that cannot be read boots nothing: the loader refuses it too
others=
if [ -f $cfg ] && "$SKYTOOL" cfg list $cfg >/dev/null; then
	"$SKYTOOL" cfg remove $cfg "$d/others.cfg"
	[ -z "$("$SKYTOOL" cfg list "$d/others.cfg")" ] || others=1
	"$SKYTOOL" cfg put $cfg "$d/boot.cfg" "$d/new.cfg"
else
	cp "$d/boot.cfg" "$d/new.cfg"
fi
[ "$2" != check ] || { echo "cust: there is room"; exit 0; }
# put FILE: as boot.cfg, in one step
put() {
	cp "$1" $cfg.new
	cmp "$1" $cfg.new
	sync
	mv $cfg.new $cfg
	sync
}
# this ROM's entry goes first: until the new one is written the loader cannot start it
if [ -n "$others" ]; then put "$d/others.cfg"; else rm -f $cfg; fi
sync
for f in /mnt/cust/multiboot/* "$to"; do [ "$f" = $cfg ] || rm -rf "$f"; done
echo "old cust files removed"
mkdir -p /mnt/cust/multiboot "$to"
cp "$d/boot.img" "$d/vendor_boot.img" "$d/dtbo.img" "$to/"
cp "$d/rom.dtb" "$d/main.drop" "$to/"
sync
for f in boot.img vendor_boot.img dtbo.img rom.dtb main.drop; do
	cmp "$d/$f" "$to/$f" || { echo "STOP: the copy of $f on cust differs"; exit 1; }
done
# last: without its entry the loader does not offer this ROM
put "$d/new.cfg"
echo done
