# pipa: boot header v3, no bootconfig, no build.prop in the boot ramdisk. Made from the v4 fixtures. No phone.
. tests/lib.sh
fx patch; fx ramdisk; fx skyflash; fx permissive
poke() { printf "$3" | dd of="$1" bs=1 seek="$2" conv=notrunc 2>/dev/null; }

# patch-boot: a v3 boot gets pipa's loader, a v4 one sky's; the unloader gives the same file back
cp $t/patch/boot.img $t/v3.img; poke $t/v3.img 40 '\003'; poke $t/v3.img 1580 '\000\000\000\000'
cp $t/v3.img $t/v3_419.img
# 4.19: the branch is the first word, the text offset is 0x80000
dd if=$t/v3.img of=$t/v3_419.img bs=1 skip=4100 seek=4096 count=4 conv=notrunc 2>/dev/null
poke $t/v3_419.img 4100 '\000\000\000\000\000\000\010\000'
for f in v3 v3_419; do
    "$SKYTOOL" patch-boot $t/$f.img $t/$f.out >/dev/null
    grep -q 'LOADER FOR PIPA' $t/$f.out || die "$f: not pipa's loader"
    stops "already patched" "$SKYTOOL" patch-boot $t/$f.out $t/twice.img
    "$SKYTOOL" unloader $t/$f.out $t/$f.img $t/$f.back >/dev/null
    same $t/$f.back $t/$f.img
done
[ "$(od -An -tx1 -j4100 -N8 $t/v3_419.out | tr -d ' ')" = 0000000000000800 ] || die "4.19: more than the branch changed"
"$SKYTOOL" patch-boot $t/patch/boot.img $t/v4.out >/dev/null
no grep -q 'LOADER FOR PIPA' $t/v4.out

# flash_loader.sh: never the other phone's loader
mkdir $t/bin $t/dev $t/sd $t/tmp
sed -e "s|/dev/block/by-name|$t/dev|g" -e "s|/sdcard/Download|$t/sd|g" -e "s|/proc/sys/vm/drop_caches|$t/drop|g" \
    tools/flash_loader.sh > $t/flash.sh
no grep -qE '/dev/block|/sdcard|/proc/sys' $t/flash.sh
printf '#!/bin/sh\nexec sh -c "$2"\n' > $t/bin/su
printf '#!/bin/sh\ncase $1 in ro.product.device) echo $DEVICE;; ro.boot.sky_loader) ;; *) echo _a;; esac\n' > $t/bin/getprop
printf '#!/bin/sh\nstat -c %%s "$2"\n' > $t/bin/blockdev
chmod +x $t/bin/*
flash() { cp "$2" $t/dev/boot_a; DEVICE=$1 BOOT=$2 PATH=$t/bin:$PATH TMPDIR=$t/tmp bash $t/flash.sh 2>&1; }
stops "loader for sky, but the phone is pipa" flash pipa $t/patch/boot.img; same $t/dev/boot_a $t/patch/boot.img
stops "loader for pipa, but the phone is sky" flash sky $t/v3.img; same $t/dev/boot_a $t/v3.img
flash pipa $t/v3.img | grep -q 'FLASH OK' || die "pipa: not flashed"
grep -q 'LOADER FOR PIPA' $t/dev/boot_a

# the patched init goes in, and build.prop is made if there is none (v3 only)
cp $t/ramdisk/noprop.img $t/np.img
no "$SKYTOOL" patch-ramdisk $t/np.img $t/ramdisk/init $t/np4.out
poke $t/np.img 40 '\003'
truncate -s +1M $t/np.img
"$SKYTOOL" patch-ramdisk $t/np.img $t/ramdisk/init $t/np.out >/dev/null
"$SKYTOOL" ramdisk-has $t/np.out "ro.gsid.image_running=1" || die "no build.prop"
"$SKYTOOL" ramdisk-has $t/np.out "system/etc/ramdisk/build.prop" || die "no build.prop entry"

# the same with gzip ramdisks, as pipa has them: they stay gzip
le32() { printf "\\\\%03o" $(($1 & 255)) $(($1 >> 8 & 255)) $(($1 >> 16 & 255)) $(($1 >> 24)); }
mkdir -p $t/rd/system/etc; echo old > $t/rd/init; chmod 755 $t/rd/init
(cd $t/rd && find . | cpio -o -H newc --quiet | gzip -n > $t/rd.gz)
k=$(od -An -tu4 -j8 -N4 $t/np.img | tr -d " "); at=$((4096 + (k + 4095) / 4096 * 4096))
head -c $at $t/np.img > $t/gz.img; cat $t/rd.gz >> $t/gz.img; truncate -s +4M $t/gz.img
poke $t/gz.img 12 "$(le32 $(stat -c %s $t/rd.gz))"
"$SKYTOOL" patch-ramdisk $t/gz.img $t/ramdisk/init $t/gz.out >/dev/null
"$SKYTOOL" check $t/gz.out
n=$(od -An -tu4 -j12 -N4 $t/gz.out | tr -d " ")
mkdir $t/un; tail -c +$((at + 1)) $t/gz.out | head -c $n | gzip -d | (cd $t/un && cpio -idm --quiet)
same $t/un/init $t/ramdisk/init
grep -qx "ro.gsid.image_running=1" $t/un/system/etc/ramdisk/build.prop || die "gzip: build.prop"

# vendor_boot: the panic target key leaves the command line, the other words stay
cp $t/permissive/vendor_boot.img $t/vb.img; poke $t/vb.img 8 '\003'
dd if=/dev/zero of=$t/vb.img bs=1 seek=28 count=2048 conv=notrunc 2>/dev/null
poke $t/vb.img 28 'a=1 androidboot.init_fatal_reboot_target=recovery b=2'
"$SKYTOOL" strip-bootconfig $t/vb.img $t/vb.out
[ "$(dd if=$t/vb.out bs=1 skip=28 count=2048 2>/dev/null | tr -d '\000')" = 'a=1 b=2' ] || die "command line"
head -c 5000 $t/vb.img > $t/cut.img
stops truncated "$SKYTOOL" strip-bootconfig $t/cut.img $t/cut.out
# the patched init finds its slot in the bootconfig (sky) or on the command line (pipa); anything odd is fatal
{ cat <<'C'
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>
namespace android::base {
bool ReadFileToString(const std::string& p, std::string* s) {
    std::ifstream f(p);
    s->assign(std::istreambuf_iterator<char>(f), {});
    return bool(f) || !s->empty();
}
}
struct Fatal { ~Fatal() { exit(3); } template <class T> Fatal& operator<<(const T&) { return *this; } };
#define LOG(x) Fatal()
C
sed -e "s|/proc/bootconfig|$t/bc|" -e "s|/proc/cmdline|$t/cl|" skytool/src/init/helpers.cpp
echo 'int main() { std::cout << SkySlot() << SkyActiveSlot(); }'; } > $t/h.cpp
g++ -std=c++17 $t/h.cpp -o $t/h
printf 'androidboot.slot_suffix = "_b"\nandroidboot.sky_loader = "rom"\n' > $t/bc; echo 'androidboot.sky_loader=no androidboot.slot_suffix=_a' > $t/cl
[ "$($t/h)" = romb ] || die "init: bootconfig"
rm $t/bc; echo 'a=1 androidboot.slot_suffix=_b xandroidboot.sky_loader=no androidboot.sky_loader=rom' > $t/cl
[ "$($t/h)" = romb ] || die "init: command line"
: > $t/bc; [ "$($t/h)" = romb ] || die "init: empty bootconfig"
for line in 'androidboot.slot_suffix=_a' 'androidboot.sky_loader=rom' 'androidboot.sky_loader=../x androidboot.slot_suffix=_a' \
    'androidboot.sky_loader= androidboot.slot_suffix=_a' 'androidboot.sky_loader=rom androidboot.slot_suffix=_c'; do
    echo "$line" > $t/cl; no $t/h
done
echo "pipa: ok"
