# app/sky/boot_once.sh with fake phone commands and paths.
set -e
root=$(cd "$(dirname "$0")/.." && pwd); t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
mkdir -p $t/bin $t/ramoops $t/mnt
sed "s#/dev/block/by-name/#$t/#g; s#/sys/module/ramoops/parameters#$t/ramoops#; s#/dev/pmsg0#$t/pmsg#; s#/mnt/cust#$t/mnt/cust#g" \
    $root/app/sky/boot_once.sh > $t/boot_once.sh
printf 'echo "$ROM"\n' > $t/status.sh
cat > $t/bin/getprop <<X
#!/bin/sh
case \$1 in ro.product.device) echo sky ;; ro.boot.slot_suffix) echo _a ;; ro.boot.sky_loader) echo "\$TESTBOOT" ;; esac
X
printf '#!/bin/sh\nfor a; do d=$a; done\nmkdir -p "$d/multiboot"\n' > $t/bin/mount
printf '#!/bin/sh\n[ ! -e %s/busy ]\n' $t > $t/bin/umount
printf '#!/bin/sh\necho "$1" > %s/rebooted\n' $t > $t/bin/reboot
chmod +x $t/bin/*; export PATH=$t/bin:$PATH ROM=Installed TESTBOOT=
reset() {
    rm -rf $t/rebooted $t/mnt/cust $t/busy; : > $t/pmsg
    printf 'x\0SKY LOADER B20\0y' > $t/boot_a
    echo 2847932416 > $t/ramoops/mem_address; echo 2097152 > $t/ramoops/mem_size; echo 2097152 > $t/ramoops/pmsg_size
}
stops() {   # message: it must stop without rebooting or leaving a note
    out=$(sh $t/boot_once.sh 2>&1) && { echo "boot_once: did not stop: $1"; exit 1; }
    case $out in *"$1"*) ;; *) echo "boot_once: wanted '$1', got: $out"; exit 1 ;; esac
    [ ! -e $t/rebooted ] && [ ! -s $t/pmsg ] || { echo "boot_once: acted although: $1"; exit 1; }
}
reset; sh $t/boot_once.sh >/dev/null
[ "$(cat $t/rebooted)" = sky-once ]
read -r magic addr size note < $t/mnt/cust/multiboot/once
[ "$magic $addr $size" = "SKYONCE1 2847932416 2097152" ] && [ ${#note} = 32 ]
grep -qx "SKY-ONCE:$note" $t/pmsg
reset; printf 'x\0SKY LOADER B18\0y' > $t/boot_a;  stops "needs B20"
reset; printf 'ANDROID! stock' > $t/boot_a;        stops "not installed"
reset; TESTBOOT=rom;  export TESTBOOT;             stops "you are in the test ROM"; TESTBOOT=
reset; ROM=Incomplete; export ROM;                 stops "not completely installed"; ROM=Installed
reset; rm $t/ramoops/mem_address;                  stops "does not say"
reset; echo 0 > $t/ramoops/pmsg_size;              stops "no ramoops message area"
reset; echo 8388608 > $t/ramoops/mem_size;         stops "larger than"
reset; echo junk > $t/ramoops/mem_size;            stops "does not say"
reset; touch $t/busy;                              stops "cannot unmount"
echo "boot_once: ok"
