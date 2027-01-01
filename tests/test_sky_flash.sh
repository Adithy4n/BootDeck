# tools/sky_flash.sh against fake partitions. No root, no real block devices.
. tests/lib.sh
fx patch; fx skyflash
mkdir -p $t/bin $t/dev $t/sd $t/cust $t/proc $t/gsi $t/home $t/tmp
cp -r tools loader devices ramdisk config third_party $t/
for f in $t/tools/sky_flash.sh $t/tools/flash_loader.sh $t/tools/push_cust.sh; do
    sed -i -e "s|/dev/block/by-name|$t/dev|g" -e "s|/sdcard/Download|$t/sd|g" -e "s|/mnt/cust|$t/cust|g" \
        -e "s|/proc/sys/vm/drop_caches|$t/drop|g" -e "s|/proc/bootconfig|$t/proc/bootconfig|g" -e "s|/proc/cmdline|$t/proc/cmdline|g" \
        -e "s|/sys/firmware/fdt|$t/proc/fdt|g" -e "s|/data/gsi|$t/gsi|g" $f
done
printf '#!/bin/sh\nexec sh -c "$2"\n' > $t/bin/su
printf '#!/bin/sh\ncase $1 in ro.product.device) echo ${DEV:-sky} ;; ro.boot.sky_loader) ;; *) echo _a ;; esac\n' > $t/bin/getprop
printf '#!/bin/sh\nstat -c %%s "$2"\n' > $t/bin/blockdev
printf '#!/bin/sh\nexit 0\n' > $t/bin/mount
cp $t/bin/mount $t/bin/umount
chmod +x $t/bin/*

cp $t/skyflash/*.good $t/; mkdir $t/fx; cp $t/skyflash/fdt $t/skyflash/bootconfig $t/fx/
cur=$(grep -ao 'SKY LOADER [Bv][0-9.]*[0-9]' devices/sky/stub.bin | head -n 1 | cut -d' ' -f3)
reset() {
    rm -rf $t/sd/* $t/cust/* $t/home/*; mkdir -p $t/home/Tools
    for n in boot vendor_boot dtbo; do cp $t/$n.good $t/home/Tools/$n.img; cp $t/$n.good $t/dev/${n}_a; done
    cp $t/fx/bootconfig $t/proc/bootconfig; cp $t/fx/fdt $t/proc/fdt; echo "quiet" > $t/proc/cmdline
}
CC=gcc; export CC
run() { # answer, args
    a=$1; shift; rc=0
    out=$(echo "$a" | PATH=$t/bin:$PATH HOME=$t/home TMPDIR=$t/tmp PREFIX=$t bash $t/tools/sky_flash.sh "${dir-$t/home/Tools}" "$@" 2>&1) || rc=$?
}
expect() { [ $rc = $1 ] && echo "$out" | grep -q "$2" || { echo "FAIL $case: rc=$rc"; echo "$out"; exit 1; }; }
untouched() { cmp -s $t/dev/boot_a $t/boot.good && [ ! -e $t/cust/multiboot ] || { echo "FAIL $case: wrote"; exit 1; }; }

case=no-arg; reset; rc=0; out=$(PATH=$t/bin:$PATH HOME=$t/home bash $t/tools/sky_flash.sh 2>&1) || rc=$?; expect 1 usage; untouched
case=no-dir; dir=$t/none; run FLASH; expect 1 usage; untouched
case=spaces; reset; mkdir "$t/home/my images"; mv $t/home/Tools/* "$t/home/my images/"; dir="$t/home/my images"; run "" check; expect 0 "CHECK OK"; untouched
case=relative; reset; dir=Tools; here=$PWD; cd $t/home; run "" check; cd "$here"; expect 0 "CHECK OK"; untouched
unset dir
case=check; reset; run "" check; expect 0 "CHECK OK"; untouched
case=cancel; reset; run no; expect 1 cancelled; untouched
case=good; reset; run FLASH; expect 0 "ALL DONE"
grep -q "SKY LOADER $cur" $t/dev/boot_a
cp $t/boot.good $t/boot.small; "$SKYTOOL" trim-dt --boot $t/boot.small >/dev/null; cmp $t/cust/roms/test1/boot.img $t/boot.small; grep -q sum_kernel $t/cust/multiboot/boot.cfg
[ -s $t/cust/roms/test1/rom.dtb ]; [ -s $t/cust/roms/test1/main.drop ]; grep -q sum_drop $t/cust/multiboot/boot.cfg
[ ! -e $t/home/sky_flash_work ]
case=again; run FLASH; expect 0 "already installed"
# fresh start: leftovers of ours go, everything else on cust stays
leftovers() {
    mkdir -p $t/cust/multiboot $t/cust/roms/test1 $t/cust/roms/keep $t/cust/app
    for f in multiboot/once multiboot/lastboot.log roms/test1/old.img roms/keep/x app/y; do echo old > $t/cust/$f; done
}
kept() { [ -f $t/cust/roms/keep/x ] && [ -f $t/cust/app/y ] || { echo "FAIL $case: removed too much"; exit 1; }; }
case=fresh; reset; leftovers; run FLASH; expect 0 "old cust files removed"; kept
for f in multiboot/once multiboot/lastboot.log roms/test1/old.img; do [ ! -e $t/cust/$f ] || { echo "FAIL $case: $f left"; exit 1; }; done
for how in check cancel; do
    case=fresh-$how; reset; leftovers
    if [ $how = check ]; then run "" check; expect 0 "CHECK OK"; else run no; expect 1 cancelled; fi
    [ -f $t/cust/multiboot/once ] && [ -f $t/cust/roms/test1/old.img ] || { echo "FAIL $case: wiped"; exit 1; }
done
case=fresh-bad-input; reset; leftovers; truncate -s 100 $t/home/Tools/boot.img; run FLASH; expect 1 STOP
[ -f $t/cust/roms/test1/old.img ] || { echo "FAIL $case: wiped"; exit 1; }
# a failed copy leaves no boot.cfg, so the loader boots the main ROM
case=fresh-copy-fails; reset; leftovers; echo old > $t/cust/multiboot/boot.cfg
printf '#!/bin/sh\ncase "$*" in *vendor_boot.img*roms/test1*) exit 1 ;; esac\nexec %s "$@"\n' "$(command -v cp)" > $t/bin/cp; chmod +x $t/bin/cp
run FLASH; rm $t/bin/cp; expect 1 "copying to cust failed"; kept
[ ! -e $t/cust/multiboot/boot.cfg ] && cmp -s $t/dev/boot_a $t/boot.good || { echo "FAIL $case"; exit 1; }
# cust cannot be mounted: nothing is deleted
case=fresh-no-mount; reset; leftovers; printf '#!/bin/sh\nexit 32\n' > $t/bin/mount
run FLASH; printf '#!/bin/sh\nexit 0\n' > $t/bin/mount; expect 1 "copying to cust failed"
[ -f $t/cust/roms/test1/old.img ] || { echo "FAIL $case: wiped"; exit 1; }
case=older; reset; "$SKYTOOL" patch-boot $t/boot.good $t/old >/dev/null
sed "s/SKY LOADER $cur/SKY LOADER $(echo $cur | tr 0-9 9)/g" $t/old > $t/dev/boot_a; run FLASH; expect 0 "FLASH OK"
case=missing; reset; rm $t/home/Tools/dtbo.img; run FLASH; expect 1 "missing"; untouched
case=truncated; reset; truncate -s 100 $t/home/Tools/boot.img; run FLASH; expect 1 "STOP"; untouched
case=corrupt; reset; echo junk > $t/home/Tools/vendor_boot.img; run FLASH; expect 1 "not a vendor_boot"; untouched
case=prepatched; reset; cp $t/old $t/home/Tools/boot.img; run FLASH; expect 1 "already patched"; untouched
case=other-rom; reset; printf z >> $t/home/Tools/vendor_boot.img; run FLASH; expect 1 "init-patched"; untouched
case=bad-init; echo junk > $t/home/Tools/init-patched; run FLASH; expect 1 "not the sky init"; untouched
case=not-sky; reset; DEV=other; export DEV; run FLASH; unset DEV; expect 1 "not sky"; untouched


# stock boot smaller than the slot, vbmeta right after the contents
case=fit; reset
cp $t/patch/fit_slot.img $t/dev/boot_a; cp $t/patch/fit_stock.img $t/home/Tools/boot.img
run FLASH; expect 0 "ALL DONE"
[ "$(stat -c %s $t/dev/boot_a)" = $((4 << 20)) ]; grep -q "SKY LOADER" $t/dev/boot_a
# the footer (big endian, offset 20) still points at the vbmeta blob
be() { printf '%d' 0x$(tail -c 64 $t/dev/boot_a | od -An -tx1 -j$1 -N8 | tr -d ' \n'); }
off=$(be 20) size=$(be 28)
[ $size = 2004 ] && [ "$(dd if=$t/dev/boot_a iflag=skip_bytes,count_bytes skip=$off count=4 2>/dev/null)" = AVB0 ] ||
    die "fit: vbmeta lost"

# another ROM: real patch-ramdisk, strip-bootconfig and rom-dtb, with fake images
# fixed line: nothing reads it, and the PC's own kernel has no fixture on new runners
cp $t/skyflash/rom_boot_6.6 $t/rom_boot
for f in main_vb main_bo rom_vb rom_bo init; do cp $t/skyflash/$f $t/$f; done
rom() {
    reset
    cp $t/main_vb $t/dev/vendor_boot_a; cp $t/main_bo $t/dev/dtbo_a
    cp $t/rom_boot $t/home/Tools/boot.img; cp $t/rom_vb $t/home/Tools/vendor_boot.img; cp $t/rom_bo $t/home/Tools/dtbo.img
    cp $t/init $t/home/Tools/init-patched
}
case=rom; rom; run FLASH; expect 0 "ALL DONE"; echo "$out" | grep -q "another ROM"
grep -q "SKY LOADER $cur" $t/dev/boot_a
[ -f $t/cust/roms/test1/rom.dtb ]; grep -q "sum_dtb" $t/cust/multiboot/boot.cfg
! cmp -s $t/cust/roms/test1/boot.img $t/rom_boot
case=hw-rom; rom; SKY_ABL_HW=1; export SKY_ABL_HW; run FLASH; expect 1 "stock copies only"; untouched
case=hw-stock; reset; run "" check; expect 0 "hardware values that differed"; untouched; unset SKY_ABL_HW
case=rom-check; rom; run "" check; expect 0 "CHECK OK"; untouched
case=rom-no-board; rom; cp $t/rom_boot $t/home/Tools/vendor_boot.img; run FLASH; expect 1 "STOP"; untouched

# remove the loader; test set from the running ROM
case=unpatch-none; reset; dir=unpatch; run UNPATCH; expect 0 "nothing to do"; untouched
case=unpatch; reset; unset dir; run FLASH; expect 0 "ALL DONE"
dir=unpatch; run "" check; expect 0 "CHECK OK"
grep -q "SKY LOADER" $t/dev/boot_a || { echo "FAIL $case: check wrote"; exit 1; }
run no; expect 1 cancelled; run UNPATCH; expect 0 "LOADER REMOVED"; cmp $t/dev/boot_a $t/boot.good
case=unpatch-nostock; reset; unset dir; run FLASH; expect 0 "ALL DONE"; rm -rf $t/sd/* $t/home/Tools
cp $t/dev/boot_a $t/patched
# a loader before v0.2 kept no record: it needs a stock image
sed "s/SKYUNDO1/XXXXXXXX/" $t/patched > $t/dev/boot_a; cp $t/dev/boot_a $t/old_loader
dir=unpatch; run UNPATCH; expect 1 "no stock boot"; cmp $t/dev/boot_a $t/old_loader
cp $t/patched $t/dev/boot_a; run UNPATCH; expect 0 "LOADER REMOVED"; ! grep -q "SKY LOADER" $t/dev/boot_a
case=current; reset; dir=current; run "" check; expect 0 "stock copies"; untouched
run FLASH; expect 0 "ALL DONE"; run FLASH; expect 0 "already installed"
case=test-boot; reset
printf '#!/bin/sh\ncase $1 in ro.product.device) echo sky ;; ro.boot.sky_loader) echo rom ;; *) echo _a ;; esac\n' > $t/bin/getprop
run FLASH; expect 1 "test boot"; untouched
unset dir
echo "sky_flash: ok"
