# vendor-fix and prop-guard. No root: the copy already has the source's owner.
. tests/lib.sh
mkdir -p $t/src/etc
printf '%s\n' '/dev/block/by-name/userdata /data f2fs noatime formattable' \
    '/dev/block/by-name/metadata /metadata ext4 ro formattable' \
    '/dev/block/by-name/misc /misc emmc defaults defaults' \
    'system /system erofs ro wait,avb=vbmeta_system,logical' > $t/src/etc/fstab.qcom
echo '/dev/block/zram0 none swap defaults zramsize=1' > $t/src/etc/fstab.zram
cp -a $t/src $t/dst
chmod 700 $t/dst            # as on the phone: the top folder differs after the copy
"$SKYTOOL" vendor-fix $t/src $t/dst > $t/out
grep -q 'patched fstab.qcom' $t/out
[ "$(stat -c %a $t/dst)" = "$(stat -c %a $t/src)" ] || die "top folder mode not restored"
! grep -q avb $t/dst/etc/fstab.qcom || die "avb left"
grep -q '^/dev/block/mapper/userdata_sky /data ' $t/dst/etc/fstab.qcom
same $t/src/etc/fstab.zram $t/dst/etc/fstab.zram

name=ro.crypto.metadata_init_delete_all_keys.enabled
mkdir $t/p
printf 'a=1\n%s=true\nb=2\n' $name > $t/p/build.prop
no "$SKYTOOL" prop-guard check $t/p
"$SKYTOOL" prop-guard fix $t/p >/dev/null
printf 'a=1\n%s=false\nb=2\n' $name > $t/want; same $t/p/build.prop $t/want
"$SKYTOOL" prop-guard check $t/p >/dev/null
printf '%s?=1\n' $name > $t/p/build.prop; no "$SKYTOOL" prop-guard check $t/p
printf '# %s=true\n' $name > $t/p/build.prop
"$SKYTOOL" prop-guard check $t/p >/dev/null
ln -s /nonexistent $t/p/x.prop              # not followed
"$SKYTOOL" prop-guard check $t/p >/dev/null
echo "    setprop $name true" > $t/p/a.rc
no "$SKYTOOL" prop-guard fix $t/p
echo "vendor_fix: ok"
