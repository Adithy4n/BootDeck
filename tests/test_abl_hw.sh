# merge_dt --abl-hw with small trees; built with cc. No phone.
. tests/lib.sh
fx abl_hw
d=$t/abl_hw
L=third_party/libfdt
cc -w -Iloader -Idevices/sky -I$L tools/merge_dt.c loader/prepare.c loader/merge.c $L/fdt.c $L/fdt_ro.c $L/fdt_rw.c \
    $L/fdt_wip.c $L/fdt_sw.c $L/fdt_overlay.c $L/fdt_strerror.c -o $t/merge_dt
$t/merge_dt --abl-hw $d/abl $d/own | grep -q 'differed: 2'
$t/merge_dt --abl-hw $d/abl $d/own | grep -q 'differed: 0'
printf junk > $d/own
no $t/merge_dt --abl-hw $d/abl $d/own
[ "$(cat $d/own)" = junk ] || die "abl_hw: changed a bad file"
echo "abl_hw: ok"
