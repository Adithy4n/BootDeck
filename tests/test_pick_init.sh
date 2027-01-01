# pick-init
. tests/lib.sh
fx pick
d=$t/pick
for p in r1:16.0.0_r1 r4:16.0.0_r4 c1:17.0.0_r1 c2:17.0.0_r2; do
    [ "$("$SKYTOOL" pick-init $d/${p%:*}.zip)" = "android-${p#*:}" ] || die "pick ${p%:*}"
done
for z in bad_build bad_sdk empty spoof; do no "$SKYTOOL" pick-init $d/$z.zip; done
stops STOP "$SKYTOOL" pick-init $d/junk.zip
# a ROM that reports the stock Android 15 fingerprint: the boot ramdisk decides
[ "$("$SKYTOOL" pick-init $d/spoof.zip $d/boot_real.img)" = android-17.0.0_r1 ] || die "spoof"
no "$SKYTOOL" pick-init $d/spoof.zip $d/boot_none.img
no "$SKYTOOL" pick-init $d/spoof.zip $d/boot_odd.img
no "$SKYTOOL" pick-init $d/spoof36.zip $d/boot_real.img
echo "pick_init: ok"
