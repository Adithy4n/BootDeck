# boot-log on and off with a fake test super and cust: the ROM's own policy files never change, also in an erofs odm
. tests/lib.sh
. tests/fake_phone.sh
fx ramdisk; fx pick; fx sepolicy     # sepolicy: a small compiled policy, and the same with "permissive kernel"
P=$t/sepolicy/policy W=$t/sepolicy/want
case_() { # as new_case, with a cust
    new_case
    cp $P $pol; [ ! -e $odmpol ] || cp $P $odmpol
    mkdir -p $c/custdev/roms/test1
    export SKY_CUST=$c/cust SKY_CUST_DEV=$c/custdev
    mine=$parts/vendor_a/etc/sky_log_policy
}
go() { "$SKYTOOL" boot-log $c/bin/imgtool "$@"; }
clean() { same $pol $P; [ ! -e $odmpol ] || same $odmpol $P; [ ! -e $c/work ] || die "work left"; [ ! -e $mine.new ] || die "half a file left"
    [ ! -e $c/calls ] || [ "$(tail -n 1 $c/calls)" = "unmap-image super" ] || die "super left mapped"; }

case_; go on >/dev/null; same $mine $W; clean
go on >/dev/null; same $mine $W; clean
go off >/dev/null; [ ! -e $mine ] || die "policy left"; clean
go off >/dev/null    # nothing to take back is fine
# a newer policy version
case_; cp $P"33" $pol; go on >/dev/null; same $mine $W"33"

EROFSODM=1; export EROFSODM
ODM=1 case_; go on > $t/out; grep -q odm_a $t/out; same $mine $W; clean
go off >/dev/null; [ ! -e $mine ]; clean
unset EROFSODM

# a refusal leaves no policy
for kind in PLAT=bb BROKEN=1 DEVICE=other REAL=1; do
    export "$kind"; case_; unset "${kind%=*}"
    stops STOP go on
    [ ! -e $mine ] || die "$kind: wrote a policy"; clean
done
case_; BADMOUNT=1; export BADMOUNT; stops "I/O error" go on; unset BADMOUNT; [ ! -e $c/work ]
case_; echo junk junk junk junk > $pol; stops "not a compiled SELinux policy" go on; [ ! -e $mine ]

# init: which init the ROM needs
init() { "$SKYTOOL" boot-log init; }
case_; b=$c/custdev/roms/test1; cp $t/pick/boot_real.img $b/boot.img; : > $b/vendor_boot.img
[ "$(init)" = android-17.0.0_r1 ] || die "init: $(init)"
"$SKYTOOL" patch-ramdisk $t/ramdisk/boot.img $t/ramdisk/init $b/noid.img >/dev/null; mv $b/noid.img $b/boot.img; stops STOP init
# a ROM that names its build only in the OTA: Flash ROM wrote it down
cp $t/ramdisk/noprop.img $t/np.img; truncate -s +1M $t/np.img
"$SKYTOOL" patch-ramdisk $t/np.img $t/ramdisk/init $t/np.out CQ2A.260820.002-CP2A.260605.016 >/dev/null; cp $t/np.out $b/boot.img
[ "$(init)" = android-17.0.0_r1 ] || die "init, build ID written down: $(init)"
# rooted: Magisk packs the init away, so it cannot be swapped
{ cat $t/ramdisk/init; echo .backup/.magisk; } > $t/rooted
"$SKYTOOL" patch-ramdisk $t/ramdisk/boot.img $t/rooted $t/r.img >/dev/null; cp $t/r.img $b/boot.img; stops "Undo root" init
echo "boot log: ok"
