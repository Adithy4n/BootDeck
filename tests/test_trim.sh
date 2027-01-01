# trim-dt
. tests/lib.sh
fx trim
d=$t/trim
cp $d/boot.img $t/b.img
"$SKYTOOL" trim-dt --boot $t/b.img >/dev/null; same $t/b.img $d/want_boot.img
"$SKYTOOL" trim-dt --boot $t/b.img >/dev/null; same $t/b.img $d/want_boot.img
for f in boot_short junk; do cp $d/$f.img $t/x.img; no "$SKYTOOL" trim-dt --boot $t/x.img; same $t/x.img $d/$f.img; done
mkdir $t/o
"$SKYTOOL" trim-dt $d/vendor_boot.img $d/dtbo.img --dtb 8 --dtbo 27 -o $t/o >/dev/null
for f in vendor_boot_trim.img dtbo_trim.img; do same $t/o/$f $d/want/$f; done
: > $t/empty; head -c 100 $d/vendor_boot.img > $t/short
for f in empty short junk.img; do
    [ $f = junk.img ] && f=../trim/junk.img
    no "$SKYTOOL" trim-dt $t/$f $d/dtbo.img --dtb 8 --dtbo 27 -o $t/o
    no "$SKYTOOL" trim-dt $d/vendor_boot.img $t/$f --dtb 8 --dtbo 27 -o $t/o
done
# already trimmed: the chosen index is gone
no "$SKYTOOL" trim-dt $d/want/vendor_boot_trim.img $d/want/dtbo_trim.img --dtb 8 --dtbo 27 -o $t/o
echo "trim: ok"
