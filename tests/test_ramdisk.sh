# patch-ramdisk, check, ramdisk-has
. tests/lib.sh
fx ramdisk
d=$t/ramdisk
"$SKYTOOL" patch-ramdisk $d/boot.img $d/init $t/out.img >/dev/null
same $t/out.img $d/want.img
"$SKYTOOL" check $t/out.img
no "$SKYTOOL" check $d/boot.img
"$SKYTOOL" ramdisk-has $t/out.img ro.gsid.image_running=1
no "$SKYTOOL" ramdisk-has $t/out.img "not in there"
for f in noprop noinit symlink badcpio truncated corrupt; do
    no "$SKYTOOL" patch-ramdisk $d/$f.img $d/init $t/$f.img
    [ ! -e $t/$f.img ] || die "$f: wrote"
done
echo junk > $t/junk
no "$SKYTOOL" patch-ramdisk $t/junk $d/init $t/j.img
no "$SKYTOOL" patch-ramdisk $d/boot.img $t/junk $t/k.img
echo "ramdisk: ok"
