# Root, from the MAIN ROM: sh boot_once.sh   (PY = python, for the checks in status.sh)
# Reboots into the test ROM for one boot only. Leaves a note in RAM (the kernel's ramoops area) and tells the
# loader on cust where to look; the loader (B20 or newer) erases the note and boots the test ROM. The boot after
# that is the main ROM again. Writes: /multiboot/once on cust and /dev/pmsg0 (RAM).
here=$(cd "$(dirname "$0")" && pwd)
ramoops=/sys/module/ramoops/parameters
pmsg=/dev/pmsg0
once=/mnt/cust/multiboot/once
die() { echo "STOP: $*"; exit 1; }

[ "$(getprop ro.product.device)" = sky ] || die "this phone is not sky"
[ -z "$(getprop ro.boot.sky_loader)" ] || die "you are in the test ROM; reboot to the main ROM first"
p=/dev/block/by-name/boot$(getprop ro.boot.slot_suffix)
[ -r "$p" ] || die "cannot read $p"
tag=$(grep -ao "SKY LOADER B[0-9]*" "$p" | head -n 1)
[ -n "$tag" ] || die "the loader is not installed (Loader button, then Install loader)"
[ "${tag##*B}" -ge 20 ] || die "the loader is ${tag##* }; this needs B20 (Loader button, then Install loader)"
# read ALL of it: "| head" can kill status.sh before it unmounts cust, and the mount below is then "busy"
state=$(sh "$here/status.sh" rom) || true
[ "$(echo "$state" | head -n 1)" = Installed ] || die "the test ROM is not completely installed (ROM button)"

addr=$(cat $ramoops/mem_address 2>/dev/null)
size=$(cat $ramoops/mem_size 2>/dev/null)
msgs=$(cat $ramoops/pmsg_size 2>/dev/null)
for v in "$addr" "$size" "$msgs"; do
    case $v in ''|*[!0-9]*) die "this kernel does not say where its ramoops RAM is" ;; esac
done
[ "$addr" != 0 ] && [ "$msgs" != 0 ] || die "this kernel has no ramoops message area"
[ "$size" -le 4194304 ] || die "the ramoops area is larger than the loader reads ($size bytes)"
[ -e $pmsg ] || die "$pmsg is missing"
note=$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')
[ ${#note} = 32 ] || die "no random number"

mkdir -p /mnt/cust
mount -t ext4 /dev/block/by-name/cust /mnt/cust || die "cannot mount cust"
trap 'sync; umount /mnt/cust 2>/dev/null' EXIT
echo "SKYONCE1 $addr $size $note" > $once || die "cannot write to cust"
[ "$(cat $once)" = "SKYONCE1 $addr $size $note" ] || die "cust did not keep the file"
sync
umount /mnt/cust || die "cannot unmount cust"
trap - EXIT
# several copies: one could be cut where the ring buffer wraps
for i in 1 2 3 4 5 6 7 8; do
    printf 'SKY-ONCE:%s\n' "$note" > $pmsg || die "cannot write to $pmsg"
done
sync
echo "Rebooting into the test ROM, one time. Hold nothing; tap Volume Up in the loader to cancel."
reboot sky-once
