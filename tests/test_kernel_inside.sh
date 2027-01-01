# kernel-inside on a fake running ROM: its files on cust and its super image. Nothing else may ever change.
# Every case gets new folders inside the test's own temp folder: nothing is deleted here.
. tests/lib.sh
fx ramdisk; fx permissive; fx vlog
mkdir -p $t/bin; n=0
# a super with vendor_dlkm_a in place of odm_a; the table's checksum is made again
cp $t/vlog/super $t/super0
at=$(grep -abo odm_a $t/super0 | head -n 1 | cut -d: -f1); printf 'vendor_dlkm_a' | dd of=$t/super0 bs=1 seek=$at conv=notrunc 2>/dev/null
u32() { od -An -tu4 -j $1 -N 4 $t/super0 | tr -d ' '; }
h=$(u32 $((12288 + 8))); s=$(u32 $((12288 + 44)))
sum=$(tail -c +$((12288 + h + 1)) $t/super0 | head -c $s | sha256sum | cut -c1-64)
for b in $(echo $sum | sed 's/../& /g'); do printf "\\$(printf %03o 0x$b)"; done > $t/sum; [ "$(od -An -v -tx1 $t/sum | tr -d ' \n')" = $sum ] || die "test checksum"; dd if=$t/sum of=$t/super0 bs=1 seek=$((12288 + 48)) conv=notrunc 2>/dev/null
OFF=$(((2048 + 4 * 8) * 512)); truncate -s $((OFF + 8192)) $t/super0
fs_image() { { head -c 1024 /dev/zero; printf '\342\341\365\340'; echo "$1"; } > $2; truncate -s ${3:-4096} $2; }    # erofs by its magic
fs_image old $t/old.img; dd if=$t/old.img of=$t/super0 bs=1 seek=$OFF conv=notrunc 2>/dev/null
# an arm64 Image: text offset 0, size 0x20000, the magic at 56
mkdir $t/k; { printf 'NNNNNNNN'; head -c 8 /dev/zero; printf '\000\000\002'; head -c 37 /dev/zero; printf 'ARMd'; head -c 4 /dev/zero; head -c 5000 /dev/zero | tr '\0' N; } > $t/k/Image
[ "$(od -An -c -j 56 -N 4 $t/k/Image | tr -d ' ')" = ARMd ] || die "bad test kernel"
cat > $t/bin/getprop <<'P'
#!/bin/sh
case $1 in ro.product.device) echo sky;; ro.boot.sky_loader) echo "${LOADER-rom}";; ro.boot.slot_suffix) echo _b;; esac
P
# mounted = a link to the folder
printf '#!/bin/sh\nfor a; do s=$d; d=$a; done; rmdir "$d" && ln -s "$s" "$d"\n' > $t/bin/mount
printf '#!/bin/sh\nunlink "$1" && mkdir "$1"\n' > $t/bin/umount
cat > $t/bin/dm <<'D'
#!/bin/sh
# create NAME DEVICE OFFSET SIZE [ro]: a copy of that piece; remove: put back unless ro
m=$MAPS/$2
if [ "$1" = create ]; then dd if=$3 of=$m bs=512 skip=$(($4 / 512)) count=$(($5 / 512)) 2>/dev/null; echo "$3 $4 $6" > $m.at; echo $m
elif [ -f $m ]; then read dev off ro < $m.at; [ -n "$ro" ] || dd if=$m of=$dev bs=512 seek=$((off / 512)) conv=notrunc 2>/dev/null; unlink $m; unlink $m.at; fi
D
chmod +x $t/bin/*; export PATH=$t/bin:$PATH SKY_DM=$t/bin/dm
case_() { # a new phone; a boot.img other than the plain one may be given, and a clean one
    n=$((n + 1)); c=$t/case$n; r=$c/custdev/roms/test1
    mkdir -p $c/custdev/multiboot $r $c/custdev/roms/other $c/dev $c/maps $c/dl $c/cust
    cp ${1:-$t/ramdisk/want.img} $r/boot.img; [ -z "${2:-}" ] || cp $2 $r/boot.img.nomagisk
    cp $t/permissive/vendor_boot.img $r/vendor_boot.img; echo other > $c/custdev/roms/other/boot.img; echo dtbo > $r/dtbo.img
    printf 'menu ask\ndefault main\nentry main\n  type slot\nentry rom\n  sum_kernel 1\n  sum_ramdisk 2\nentry other\n  sum_kernel 3\n' > $c/custdev/multiboot/boot.cfg
    cp $t/super0 $c/dev/dm-0
    for x in 0:super 3:vendor_dlkm_b 4:system_b; do d=$c/sys/dm-${x%:*}; mkdir -p $d/dm $d/slaves; echo ${x#*:} > $d/dm/name; echo 8 > $d/size; done
    mkdir $c/sys/dm-3/slaves/dm-0 $c/sys/sda
    export SKY_SYS=$c/sys SKY_DEV=$c/dev SKY_CUST=$c/cust SKY_CUST_DEV=$c/custdev SKY_DOWNLOAD=$c/dl MAPS=$c/maps
    cp -a $c/custdev $c/before
}
zip_() { # NAME SCRIPT FILE...: with a META-INF that must never be read
    z=$t/zip_$1; mkdir -p $z/META-INF/com/google/android; printf "$2" > $z/anykernel.sh; echo 'echo evil' > $z/META-INF/com/google/android/update-binary; name=$1; shift 2
    for f; do cp $f $z/; done; (cd $z && zip -qr ../$name.zip .)
}
go() { "$SKYTOOL" kernel-inside $t/$1.zip; }
tidy() {
    [ -z "$(ls $c/maps)" ] && [ ! -L $c/cust ] || die "left mapped or mounted"; [ -z "$(find $c/custdev -name '*.new')" ] || die "half files left"
    same $c/custdev/roms/other/boot.img $c/before/roms/other/boot.img; same $r/dtbo.img $c/before/roms/test1/dtbo.img
}
untouched() { diff -r $c/before $c/custdev >/dev/null || die "$1: cust changed"; same $c/dev/dm-0 $t/super0; tidy; }
H='boot_attributes() {\nx;\n}\nBLOCK=boot;\n. tools/ak3-core.sh;\n'
kernel_in() { tail -c +4097 $1 | head -c $(stat -c %s $t/k/Image) | cmp -s - $t/k/Image; }

zip_ kernel "${H}split_boot;\nflash_boot;\n" $t/k/Image
case_; go kernel > $t/out; kernel_in $r/boot.img || die "no new kernel"; "$SKYTOOL" check $r/boot.img
same $r/vendor_boot.img $t/permissive/vendor_boot.img; same $c/dev/dm-0 $t/super0; tidy; no grep -q evil $t/out
"$SKYTOOL" sums $r/boot.img $r/vendor_boot.img | awk '$1=="sum_kernel"||$1=="sum_ramdisk"{print $1,$2}' | sort > $t/s1
awk '$1=="entry"{e=$2} e=="rom"&&/sum_/{print $1,$2}' $c/custdev/multiboot/boot.cfg | sort > $t/s2; same $t/s1 $t/s2
grep -q 'sum_kernel 3' $c/custdev/multiboot/boot.cfg || die "the other ROM's entry changed"
same $c/dl/sky_kernel_backup/boot.img $t/ramdisk/want.img

mkdir $t/d1; fs_image new $t/d1/vendor_dlkm.img 3000; cp $t/d1/vendor_dlkm.img $t/want; truncate -s 4096 $t/want
zip_ both "${H}write_boot;\n" $t/k/Image $t/d1/vendor_dlkm.img
case_; go both >/dev/null; kernel_in $r/boot.img; tidy
tail -c +$((OFF + 1)) $c/dev/dm-0 | head -c 4096 | cmp - $t/want || die "vendor_dlkm is wrong"
cmp -n $OFF $c/dev/dm-0 $t/super0 || die "wrote before the partition"
tail -c +$((OFF + 4097)) $c/dev/dm-0 > $t/a; tail -c +$((OFF + 4097)) $t/super0 | cmp - $t/a || die "wrote past the partition"
same $c/dl/sky_kernel_backup/vendor_dlkm.img $t/old.img

# refusals: nothing at all changes
case_; LOADER=; export LOADER; stops "main ROM" go both; unset LOADER; untouched main
case_; rmdir $c/sys/dm-3/slaves/dm-0; mkdir $c/sys/dm-3/slaves/sda20; stops "does not lie in the ROM's own super" go both; untouched "real super"
case_; mkdir $c/sys/dm-3/slaves/sda20; stops "does not lie" go both; untouched "two disks"
case_; echo other > $c/sys/dm-0/dm/name; stops "named super" go both; untouched "no super image"
case_; echo super > $c/sys/dm-4/dm/name; stops "expected one" go both; untouched "two super images"
case_; echo 16 > $c/sys/dm-3/size; stops "does not match" go both; untouched size
case_; echo other > $c/sys/dm-3/dm/name; stops "has no vendor_dlkm" go both; untouched "no partition"
mkdir $t/d2 $t/d3 $t/d4; fs_image new $t/d2/vendor_dlkm.img 8192; zip_ big "${H}write_boot;\n" $t/k/Image $t/d2/vendor_dlkm.img; case_; stops "flash it from the main ROM" go big; untouched big
echo junk > $t/d3/vendor_dlkm.img; zip_ junk "${H}write_boot;\n" $t/k/Image $t/d3/vendor_dlkm.img; case_; stops "raw (not sparse)" go junk; untouched junk
echo x > $t/d3/dtb; zip_ dtb "${H}write_boot;\n" $t/k/Image $t/d3/dtb; case_; stops "dtb cannot be changed from inside" go dtb; untouched dtb
zip_ drop "remove_dlkm vendor_dlkm\n"; case_; stops "cannot be removed" go drop; untouched remove
zip_ sh "${H}dd if=x of=/dev/block/sda;\n" $t/k/Image; case_; stops "not supported" go sh; untouched shell
echo junk > $t/d4/Image; zip_ bad "${H}flash_boot;\n" $t/d4/Image; case_; stops "ARM64" go bad; untouched "bad kernel"
mkdir $t/d5; echo 'flash_kernel=true' > $t/d5/flash.sh; (cd $t/d5 && zip -qr ../none.zip .); case_; stops "no anykernel.sh" go none; untouched "no script"

# cust fails half way: the old modules come back, and the old sums make the loader start the main ROM
case_; mkdir $c/custdev/multiboot/boot.cfg.new; stops STOP go both; same $c/dev/dm-0 $t/super0; [ -z "$(ls $c/maps)" ]
same $c/custdev/multiboot/boot.cfg $c/before/multiboot/boot.cfg

# rooted: the init is packed away. The clean image answers for it, and gets the kernel too
sed 's/sky: device setup failed/sky: packed away by test/g' $t/ramdisk/init > $t/i; echo .backup/.magisk >> $t/i
"$SKYTOOL" patch-ramdisk $t/ramdisk/boot.img $t/i $t/rooted.img >/dev/null
case_ $t/rooted.img; stops "patched init" go kernel; untouched "rooted, no clean image"
case_ $t/rooted.img $t/ramdisk/want.img; go kernel >/dev/null; kernel_in $r/boot.img && kernel_in $r/boot.img.nomagisk || die "rooted: kernel"
"$SKYTOOL" check $r/boot.img.nomagisk; no "$SKYTOOL" check $r/boot.img; tidy
echo "kernel inside: ok"
