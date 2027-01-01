# trim-dt --ref (pick the entry for the same board) and collect-dt
. tests/lib.sh
fx dtmatch
d=$t/dtmatch
run() { "$SKYTOOL" trim-dt "$1" $d/dtbo.img --dtb 0 --dtbo 0 --ref $d/ref_vb.img $d/ref_dtbo.img -o $t/o; }
mkdir $t/o
run $d/vb.img > $t/log
grep -q "taking DTB 2 and overlay 1" $t/log || die "picked: $(cat $t/log)"
for f in vendor_boot_trim.img dtbo_trim.img; do same $t/o/$f $d/want/$f; done
rm $t/o/*
stops "0 different entries match" run $d/vb_none.img
stops "2 different entries match" run $d/vb_two.img
stops "no such entry in the reference" "$SKYTOOL" trim-dt $d/vb.img $d/dtbo.img --dtb 9 --dtbo 0 \
    --ref $d/ref_vb.img $d/ref_dtbo.img -o $t/o
[ -z "$(ls $t/o)" ] || die "a refused run wrote files"

# collect-dt reads fixed names in the current folder
mkdir $t/c
cp $d/abl.dtb $t/c/; cp $d/vb.img $t/c/vendor_boot.img; cp $d/dtbo.img $t/c/
case $SKYTOOL in /*) tool=$SKYTOOL ;; *) tool=$root/$SKYTOOL ;; esac
(cd $t/c && "$tool" collect-dt out.zip 2 1 >/dev/null)
unzip -p $t/c/out.zip abl.dtb > $t/got; same $t/got $d/want/abl.dtb
for f in base.dtb overlay.dtbo; do [ "$(unzip -p $t/c/out.zip $f | wc -c)" -gt 40 ] || die "$f is missing"; done
# the trees must be the same ones trim-dt picked
unzip -p $t/c/out.zip base.dtb > $t/got
n=$(wc -c < $t/got); dd if=$d/want/vendor_boot_trim.img bs=1 skip=12288 count=$n 2>/dev/null | cmp - $t/got || die "base.dtb"
echo "dt match: ok"
