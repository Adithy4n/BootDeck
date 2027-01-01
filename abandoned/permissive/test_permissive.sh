# permissive with a fake cust and test super
. tests/lib.sh
. tests/fake_phone.sh
fx permissive
p=$t/permissive
run_case() { # build type, image
    new_case
    echo "ro.system.build.type=$1" > $parts/system_a/system/build.prop
    mkdir -p $c/custdev/roms/test1
    path=$c/custdev/roms/test1/vendor_boot.img
    cp $p/$2.img $path
    export SKY_CUST=$c/cust SKY_CUST_DEV=$c/custdev
}
go() { "$SKYTOOL" permissive $c/bin/imgtool "$@"; }
for kind in userdebug eng; do
    run_case $kind vendor_boot
    go >/dev/null; same $path $p/want.img
    go >/dev/null; same $path $p/want.img; [ ! -e $path.new ]
    go --undo >/dev/null; same $path $p/vendor_boot.img; [ ! -e $c/work ]
done
for x in user:vendor_boot userdebug:enforcing userdebug:junk userdebug:cut userdebug:big; do
    run_case ${x%:*} ${x#*:}
    stops STOP go
    same $path $p/${x#*:}.img; [ ! -e $path.new ]; [ ! -e $c/work ] || die "$x: work left"
done
echo "permissive: ok"
