# app/sky/status.sh on fake partitions; paths are rewritten into a temp folder.
. tests/lib.sh
mkdir -p $t/bin $t/data/test/rom
sed "s#/dev/block/by-name/boot#$t/boot#; s#/data/gsi#$t/data#g" $root/app/sky/status.sh > $t/status.sh
cp $root/tools/rom.sh $t/
printf '#!/bin/sh\ncase $1 in ro.boot.slot_suffix) echo _a;; esac\n' > $t/bin/getprop
printf '#!/bin/sh\nfor a; do d=$a; done\ncp -r %s/cust/. "$d"\n' $t > $t/bin/mount
printf '#!/bin/sh\nrm -rf "$1"/*\n' > $t/bin/umount
chmod +x $t/bin/*; export PATH=$t/bin:$PATH SKYTOOL=true
first() { sh $t/status.sh $1 | head -n 1; }
is() { [ "$(first $1)" = "$2" ] || { echo "status $1: wanted $2, got $(first $1)"; exit 1; }; }
printf 'ANDROID! stock' > $t/boot_a;          is loader "Not installed"
printf 'x\0SKY LOADER B18\0y' > $t/boot_a;    is loader "Installed (B18)"
rm $t/boot_a;                                 is loader "STOP: cannot read $t/boot_a"
mkdir -p $t/cust;                             is rom "Not installed"
touch $t/data/test/rom/super.img.0000;        is rom "Incomplete"
for n in userdata_sky metadata misc; do touch $t/data/test/rom/$n.img; done
mkdir -p $t/cust/multiboot $t/cust/roms/test1
echo "entry rom" > $t/cust/multiboot/boot.cfg
for n in boot vendor_boot dtbo; do touch $t/cust/roms/test1/$n.img; done
is rom "Installed"
SKYTOOL=false;                                     is rom "Incomplete"
printf '#!/bin/sh\nexit 1\n' > $t/bin/mount;  is rom "Unknown (cannot read cust)"
echo "status: ok"
