# tools/magisk.sh and the installer with a fake Magisk zip: our mark, one ROM's sum only, undo. No phone, no real Magisk.
. tests/lib.sh
mkdir -p $t/bin $t/cust/multiboot $t/cust/roms/test1 $t/cust/roms/lineage $t/app $t/zip/bin $t/by-name
cp tools/magisk.sh tools/rom.sh magisk/recovery/update-binary $t/app/
for p in boot_a boot_b userdata; do touch $t/by-name/$p; done
bb=$(command -v busybox) || die "needs busybox"
cp "$bb" $t/zip/bin/busybox
# magiskboot: the "ramdisk" is a text file, patching adds a line
cat > $t/zip/bin/magiskboot <<'M'
#!/bin/sh
u32() { od -An -tu4 -j $2 -N 4 "$1" | tr -d ' '; }
case $1 in
unpack) k=$(u32 $2 8); r=$(u32 $2 12); dd if=$2 bs=4096 skip=1 2>/dev/null | head -c $k > kernel
    dd if=$2 bs=4096 skip=2 2>/dev/null | head -c $r > ramdisk.cpio ;;
repack) { r=$(wc -c < ramdisk.cpio); head -c 12 $2; printf "\\$(printf %03o $((r % 256)))\\$(printf %03o $((r / 256)))\\0\\0"; head -c 4080 /dev/zero
    cat kernel; head -c $((4096 - $(wc -c < kernel))) /dev/zero; cat ramdisk.cpio; head -c $((4096 - r)) /dev/zero; } > $3 ;;
cpio) case $3 in
    test) grep -q MAGISK $2 && exit 1; exit 0 ;;
    restore) grep -v MAGISK $2 > r; mv r $2 ;;
    "extract init orig_init") cp $2 orig_init ;;
    *build.prop*) grep '^ro\.' $2 > prop ;;
    add*) echo guard >> $2 ;;
    esac ;;
esac
M
for f in magiskinit magisk init-ld; do echo x > $t/zip/bin/$f; done
echo ':' > $t/zip/bin/util_functions.sh
echo './magiskboot unpack $1; echo MAGISK >> ramdisk.cpio; ./magiskboot repack $1 new-boot.img' > $t/zip/bin/boot_patch.sh
(cd $t/zip && zip -qr ../plain.zip . && echo "sky-sandbox magisk 1 31.1" > SKYMAGISK && zip -qr ../ours.zip .)
head -c 3000 $t/ours.zip > $t/cut.zip
printf '#!/bin/sh\ncase $1 in ro.product.device) echo sky;; ro.boot.sky_loader) echo "$INTEST";; esac\n' > $t/bin/getprop
chmod +x $t/bin/* $t/zip/bin/*; export PATH=$t/bin:$PATH SKY_CUST=$t/cust SKY_BYNAME=$t/by-name
boot() { # NAME > image: kernel and ramdisk of one page each
    printf "sky: device setup failed\n/system/bin/init\nro.gsid.image_running=1\n$1\n" > $t/rd
    r=$(wc -c < $t/rd)
    { printf 'ANDROID!\100\0\0\0'; printf "\\$(printf %03o $r)\\0\\0\\0"; head -c 4080 /dev/zero
      head -c 64 /dev/zero | tr '\0' K; head -c 4032 /dev/zero; cat $t/rd; head -c $((4096 - r)) /dev/zero; }
}
boot one > $t/cust/roms/test1/boot.img; boot two > $t/cust/roms/lineage/boot.img
cfg=$t/cust/multiboot/boot.cfg
printf 'menu ask\nentry main\n  type slot\nentry rom\n  sum_ramdisk 11111111\n  sum_dtb 22222222\nentry lineage\n  sum_ramdisk 33333333\n' > $cfg
cp $cfg $t/cfg0; cp -r $t/cust/roms $t/roms0
go() { SKY_ROM=${3:-lineage} sh $t/app/magisk.sh $1 $2; }
stops "not our Magisk zip" go $t/plain.zip magisk
stops "not our Magisk zip" go $t/plain.zip check
stops "STOP" go $t/cut.zip magisk
stops "no Magisk zip" go $t/none.zip magisk
INTEST=rom; export INTEST; stops "booted through the test entry" go $t/ours.zip magisk; unset INTEST
go $t/ours.zip check >/dev/null
same $cfg $t/cfg0; diff -r $t/roms0 $t/cust/roms || die "a refusal wrote"
go $t/ours.zip magisk > $t/out || die "install: $(cat $t/out)"
grep -aq MAGISK $t/cust/roms/lineage/boot.img; grep -aq guard $t/cust/roms/lineage/boot.img
same $t/cust/roms/test1/boot.img $t/roms0/test1/boot.img
grep -q 'sum_ramdisk 11111111' $cfg && no grep -q 33333333 $cfg
s=$("$SKYTOOL" sums $t/cust/roms/lineage/boot.img $t/cust/roms/lineage/boot.img 2>/dev/null | awk '$1=="sum_ramdisk"{print $2}') || s=
[ -z "$s" ] || grep -qi "sum_ramdisk $s" $cfg || die "sum: $s, boot.cfg: $(cat $cfg)"
go $t/ours.zip magisk > $t/out || die "again: $(cat $t/out)"     # twice is fine
go $t/ours.zip unmagisk > $t/out || die "undo: $(cat $t/out)"
same $t/cust/roms/lineage/boot.img $t/roms0/lineage/boot.img
stops "no saved copy" go $t/ours.zip unmagisk
[ ! -e $t/app/magisk_work ] || die "work folder left"
echo "magisk: ok"
