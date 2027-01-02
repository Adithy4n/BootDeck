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
# no build.prop in the ramdisk (AOSPA, pipa): it is made, and names the build
cp $d/noprop.img $t/np.img; truncate -s +1M $t/np.img
"$SKYTOOL" patch-ramdisk $t/np.img $d/init $t/np.out CQ2A.260820.002-CP2A.260605.016 >/dev/null
"$SKYTOOL" check $t/np.out
"$SKYTOOL" ramdisk-has $t/np.out ro.bootimage.build.id=CQ2A.260820.002-CP2A.260605.016
no "$SKYTOOL" patch-ramdisk $t/np.img $d/init $t/np.bad "a b"
"$SKYTOOL" patch-ramdisk $d/boot.img $d/init $t/id.out CP2A.1 >/dev/null     # one that has it stays as it was
same $t/id.out $d/want.img
for f in noinit symlink badcpio truncated corrupt; do
    no "$SKYTOOL" patch-ramdisk $d/$f.img $d/init $t/$f.img
    [ ! -e $t/$f.img ] || die "$f: wrote"
done
echo junk > $t/junk
no "$SKYTOOL" patch-ramdisk $t/junk $d/init $t/j.img
no "$SKYTOOL" patch-ramdisk $d/boot.img $t/junk $t/k.img
echo "ramdisk: ok"
