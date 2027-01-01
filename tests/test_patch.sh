# patch-boot with the loader that is in this skytool
. tests/lib.sh
fx patch
"$SKYTOOL" patch-boot $t/patch/boot.img $t/out.img >/dev/null
[ "$(stat -c %s $t/out.img)" = "$(stat -c %s $t/patch/boot.img)" ] || die "size changed"
grep -q 'SKY LOADER' $t/out.img
stops "already patched" "$SKYTOOL" patch-boot $t/out.img $t/twice.img
stops "overwrite" "$SKYTOOL" patch-boot $t/patch/overwrite.img $t/o.img
stops "already patched" "$SKYTOOL" patch-boot $t/patch/oldstub.img $t/p.img
for f in twice o p; do [ ! -e $t/$f.img ] || die "$f.img was written"; done
# a kernel that is not whole must never be padded and flashed
head -c 9000 $t/patch/boot.img > $t/cut.img
stops "truncated" "$SKYTOOL" patch-boot $t/cut.img $t/c1.img
stops "truncated" "$SKYTOOL" fit-boot $t/cut.img $t/c2.img 1069056
[ ! -e $t/c1.img ] && [ ! -e $t/c2.img ] || die "a cut image was written"
echo "patch: ok"
