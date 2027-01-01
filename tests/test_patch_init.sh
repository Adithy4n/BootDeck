# patch-init on a stand-in for the Android 17 init sources
. tests/lib.sh
fx patch_init
d=$t/patch_init
cp -r $d/src $t/a; cp -r $d/src $t/b
"$SKYTOOL" patch-init $t/a >/dev/null
"$SKYTOOL" patch-init --debug-log $t/b >/dev/null
diff -r $t/a $d/want || die "patch-init output differs"
diff -r $t/b $d/want_log || die "patch-init --debug-log output differs"
mkdir -p $t/c/init
no "$SKYTOOL" patch-init $t/c
echo "patch_init: ok"
