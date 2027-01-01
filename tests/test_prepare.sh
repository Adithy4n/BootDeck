# prepare-dtb (builds merge_dt with cc)
. tests/lib.sh
fx prepare
d=$t/prepare
run() { SKY_REPO=$root "$SKYTOOL" prepare-dtb $d/vendor_boot.img $d/dtbo.img "$@"; }
run --list > $t/list
grep -q 'msm-id 0x238 0x10000' $t/list; grep -q 'overlay  0' $t/list
run --dtb 0 --dtbo 0 -o $t/rom.dtb > $t/out
same $t/rom.dtb $d/want.dtb
grep -q '^ *sum_dtb ' $t/out
stops STOP run --dtb 3 --dtbo 0 -o $t/x.dtb
echo "prepare: ok"
