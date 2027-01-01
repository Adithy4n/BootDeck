# tools/own_dtb.sh against a fake cust folder. No root or mounting.
set -e
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
r=$t/repo
mkdir -p $t/bin $r/tools $t/cust/roms/test1 $t/cust/multiboot
cp -r loader references $r/
cp tools/prepare_dtb.py tools/merge_dt.c tools/trim_dt.py tools/sums.py $r/tools/
sed -e "s|/mnt/cust|$t/cust|g" -e "s|/proc/bootconfig|$t/bootconfig|g" tools/own_dtb.sh > $r/tools/own_dtb.sh
printf '#!/bin/sh\nexec sh -c "$2"\n' > $t/bin/su
printf '#!/bin/sh\nexit 0\n' > $t/bin/mount
printf '#!/bin/sh\nexit 0\n' > $t/bin/umount
printf '#!/bin/sh\nexec python3 "$@"\n' > $t/bin/python
chmod +x $t/bin/*
printf 'androidboot.dtb_idx = "0"\nandroidboot.dtbo_idx = "0"\n' > $t/bootconfig
# the same small vendor_boot and dtbo as test_prepare.py
PYTHONDONTWRITEBYTECODE=1 python3 - $t/cust/roms/test1 <<'E'
import sys
out = sys.argv[1]
src = open("tests/test_prepare.py").read().split("with tempfile.TemporaryDirectory() as t:")[0]
exec(src)
open(out + "/vendor_boot.img", "wb").write(vb)
open(out + "/dtbo.img", "wb").write(dtbo)
E
cfg=$t/cust/multiboot/boot.cfg
dtb=$t/cust/roms/test1/rom.dtb
printf 'menu ask\ndefault main\nentry main\n  type slot\nentry rom\n  type files\n' > $cfg
cp $cfg $t/orig.cfg
run() {
    rc=0
    out=$(PATH=$t/bin:$PATH OWN_DTB_WORK=$t/work bash $r/tools/own_dtb.sh "$@" 2>&1) || rc=$?
}
expect() { [ $rc = $1 ] && echo "$out" | grep -q "$2" || { echo "FAIL $case: rc=$rc"; echo "$out"; exit 1; }; }
same_cfg() { cmp -s $cfg $t/orig.cfg || { echo "FAIL $case: boot.cfg changed"; cat $cfg; exit 1; }; }

case=good; run; expect 0 "OWN DTB READY"
[ -s $dtb ]; [ "$(grep -c '^  dtb /roms/test1/rom.dtb' $cfg)" = 1 ]; [ "$(grep -c '^  sum_dtb ' $cfg)" = 1 ]
case=twice; run; expect 0 "OWN DTB READY"; [ "$(grep -c 'dtb /' $cfg)" = 1 ]; cmp -s $cfg.before_dtb $t/orig.cfg
case=undo; run undo; expect 0 UNDONE; same_cfg
case=other; run other 0 0; expect 0 "do NOT boot"; grep -q '^  kernel other' $cfg
case=other-undo; run undo; expect 0 UNDONE; same_cfg
case=other-range; run other 9 9; expect 1 "could not prepare"; same_cfg
case=other-short; run other 0; expect 1 usage; same_cfg
case=bad-arg; run nonsense; expect 1 usage; same_cfg
case=not-last; printf 'entry other\n  type slot\n' >> $cfg; cp $cfg $t/keep; run; expect 1 "not the last"; cmp -s $cfg $t/keep; cp $t/orig.cfg $cfg
img=$t/cust/roms/test1/vendor_boot.img; cp $img $t/vb.good
case=truncated; truncate -s 100 $img; run; [ $rc != 0 ] || { echo "FAIL $case"; exit 1; }; same_cfg
case=corrupt; head -c 9000 /dev/urandom > $img; run; [ $rc != 0 ] || { echo "FAIL $case"; exit 1; }; same_cfg
case=missing; rm $img; run; [ $rc != 0 ] || { echo "FAIL $case"; exit 1; }; same_cfg
printf 'default test1\r\nentry main\n  type slot\nentry test1\r\n  image_set  test1\n  boot /roms/test1/boot.img\n' > $cfg; cp $cfg $t/old.cfg
printf 'default rom\r\nentry main\n  type slot\nentry rom\r\n  image_set  rom\n  boot /roms/test1/boot.img\n' > $t/new.cfg
case=old-name; run; expect 1 "own_dtb.sh rename"; cmp -s $cfg $t/old.cfg
case=rename; run rename; expect 0 "entry rom"; cmp -s $cfg $t/new.cfg; cmp -s $cfg.before_rename $t/old.cfg
case=rename-twice; run rename; expect 0 "already named rom"; cmp -s $cfg $t/new.cfg
case=rename-both; printf 'entry test1\nentry rom\n' > $cfg; cp $cfg $t/keep; run rename; expect 1 "both"; cmp -s $cfg $t/keep
case=rename-none; printf 'entry main\n' > $cfg; cp $cfg $t/keep; run rename; expect 1 "no entry"; cmp -s $cfg $t/keep
echo "own_dtb: ok"
