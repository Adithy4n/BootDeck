# tools/flash_loader.sh against fake partitions. No root, no real block devices.
. tests/lib.sh
fx patch
mkdir -p $t/bin $t/dev $t/sd $t/tmp $t/home
sed -e "s|/dev/block/by-name|$t/dev|g" -e "s|/sdcard/Download|$t/sd|g" \
    -e "s|/proc/sys/vm/drop_caches|$t/drop|g" tools/flash_loader.sh > $t/flash.sh
if grep -qE '/dev/block|/sdcard|/proc/sys' $t/flash.sh; then echo "FAIL: real path left"; exit 1; fi

cat > $t/bin/su <<'E'
#!/bin/sh
exec sh -c "$2"
E
cat > $t/bin/getprop <<'E'
#!/bin/sh
case $1 in ro.product.device) echo "${DEVICE:-sky}";; ro.boot.sky_loader) echo "$INTEST";; *) echo _a;; esac
E
cat > $t/bin/blockdev <<'E'
#!/bin/sh
stat -c %s "$2"
E
# FAIL_CMP=1: the check after flashing fails. 2: the one after putting the backup back fails too.
cat > $t/bin/cmp <<E
#!/bin/sh
case "\$1" in
  $t/tmp/*) [ \${FAIL_CMP:-0} -lt 1 ] || { touch $t/fails; exit 1; };;
  $t/sd/*) [ ! -e $t/fails ] || [ \${FAIL_CMP:-0} -lt 2 ] || exit 1;;
esac
exec $(command -v cmp) "\$@"
E
chmod +x $t/bin/*

# fake unpatched v4 boot.img and slot
cp $t/patch/boot.img $t/home/boot.img
# whichever build loader/ holds now
cur=$(grep -ao 'SKY LOADER [Bv][0-9.]*[0-9]' devices/sky/stub.bin | head -n 1 | cut -d' ' -f3)
low=$(echo "$cur" | tr B b)
good=$t/home/boot.img
slot=$t/dev/boot_a
bak=$t/sd/boot_before_$low.img

reset() { rm -f $t/sd/* $t/tmp/* $t/fails; cp $good $slot; cp $good $t/good; FAIL_CMP=0; }
run() {
    rc=0
    [ $# -gt 0 ] || set -- $cur
    out=$(PATH=$t/bin:$PATH HOME=$t/home TMPDIR=$t/tmp FAIL_CMP=$FAIL_CMP bash $t/flash.sh "$@" 2>&1) || rc=$?
}
expect() { # exit status, text
    [ $rc = $1 ] && echo "$out" | grep -q "$2" || { echo "FAIL $case: rc=$rc"; echo "$out"; exit 1; }
}
untouched() { cmp -s $slot $t/good || { echo "FAIL $case: slot changed"; exit 1; }; }

src=$(sed -n 's/^#define BUILD[[:space:]]*"\([Bv][0-9.]*[0-9]\)".*/\1/p' loader/stub.c)
case=default; grep -qF "build=\${1:-$src}" tools/flash_loader.sh || { echo "FAIL $case: flash_loader.sh default is not $src"; exit 1; }
case=good; reset; run; expect 0 "FLASH OK"
grep -q "SKY LOADER $cur" $slot; cmp -s $bak $t/good; [ -z "$(ls $t/tmp)" ]
case=rerun; cp $slot $t/loaded; run; expect 0 "FLASH OK"; cmp -s $bak $t/loaded; cmp -s $t/sd/boot_before_*_old_*.img $t/good
case=no-patcher; reset; SKYTOOL=$t/none run; expect 1 "STOP: patching failed"; untouched
case=no-boot; reset; mv $good $good.off; run; mv $good.off $good; expect 1 "STOP: patching failed"; untouched
case=truncated; reset; cp $good $good.off; truncate -s 100 $good; run; mv $good.off $good; expect 1 "STOP: patching failed"; untouched
case=corrupt; reset; cp $good $good.off; printf JUNK | dd of=$good conv=notrunc 2>/dev/null; run; mv $good.off $good; expect 1 "STOP: patching failed"; untouched
case=prepatched; reset; run; cp $slot $good.new; cp $good $good.off; cp $good.new $good; run; mv $good.off $good; expect 1 "STOP: patching failed"
case=wrong-build; reset; run B99; expect 1 "not B99"; untouched
case=bad-arg; reset; run "B1;x"; expect 1 usage; untouched
case=size; reset; truncate -s +4096 $slot; cp $slot $t/good; run; expect 1 "size differs"; untouched
case=no-slot; reset; rm $slot; run; expect 1 "cannot read"; [ ! -e $slot ]
case=backup-fails; reset; mv $t/sd $t/sd.real; run; mv $t/sd.real $t/sd; expect 1 "backup failed"; untouched
case=old-backup; reset; head -c 5000 /dev/zero > $bak; run; expect 0 "FLASH OK"; cmp -s $bak $t/good
[ "$(stat -c %s $t/sd/boot_before_*_old_*.img)" = 5000 ] || { echo "FAIL $case: the old backup is gone"; exit 1; }
case=old-backup-bad-write; reset; truncate -s "$(stat -c %s $slot)" $bak; FAIL_CMP=1; run; expect 1 "RESTORED from backup"; untouched
case=other-phone; reset; DEVICE=other run; expect 1 "not sky"; untouched
case=test-boot; reset; INTEST=rom run; expect 1 "test boot"; untouched
case=verify-fails; reset; FAIL_CMP=1; run; expect 1 "RESTORED from backup"; untouched
case=restore-fails; reset; FAIL_CMP=2; run; expect 1 "DO NOT REBOOT"
echo "flash: ok"
