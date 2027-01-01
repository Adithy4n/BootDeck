# rom-dtb conf, prepare and cfg with small fake images; builds merge_dt and cfg.c with cc. No phone.
. tests/lib.sh
fx rom_dtb
d=$t/rom_dtb
L=third_party/libfdt
cc -w -Iloader -Idevices/sky -I$L tools/merge_dt.c loader/prepare.c loader/merge.c $L/fdt.c $L/fdt_ro.c $L/fdt_rw.c \
    $L/fdt_wip.c $L/fdt_sw.c $L/fdt_overlay.c $L/fdt_strerror.c -o $t/merge_dt

printf '# c\ndtb 1\ndtbo 2\ntimeout 0\ndefault rom\n' > $t/conf
"$SKYTOOL" rom-dtb conf $t/conf >/dev/null
for c in 'tree abl' 'dtb 1' 'timeout 1000' 'menu' 'color red' 'dtb -1\ndtbo 1' 'menu ask\nmenu ask'; do
    printf "$c\n" > $t/conf
    stops rom.conf "$SKYTOOL" rom-dtb conf $t/conf
done

fdt=$d/abl.dtb
rd() {
    "$SKYTOOL" rom-dtb "$@" --ref-boot $d/ref_boot --ref-vendor-boot $d/ref_vb --ref-dtbo $d/ref_bo \
        --bootconfig $d/bc --fdt $fdt
}
fresh() { # vendor_boot, boot
    rm -rf $t/pre $t/in; mkdir $t/pre $t/in
    cp $d/${2:-boot.img} $t/pre/boot.img; cp $d/${1:-vendor_boot.img} $t/pre/vendor_boot.img; cp $d/dtbo.img $t/pre/dtbo.img
}
prep() { rd prepare $t/pre $t/in $t/merge_dt; }

fresh
prep > $t/out; grep -q 'DTB 0 and overlay 1' $t/out
grep -q rom-B $t/pre/rom.dtb; grep -q rom-oB $t/pre/rom.dtb; grep -q sky,prepared $t/pre/rom.dtb
grep -q rom-B $t/pre/vendor_boot.img
! grep -q rom-A $t/pre/vendor_boot.img || die "vendor_boot not trimmed"
! grep -q rom-oA $t/pre/dtbo.img || die "dtbo not trimmed"
cp config/boot.cfg $t/boot.cfg
rd cfg $t/boot.cfg $t/pre >/dev/null
grep -q 'sum_dtb ' $t/boot.cfg; grep -q 'sum_drop ' $t/boot.cfg; grep -q main_only $t/pre/main.drop
# the loader's own parser must take it
cat > $t/p.c <<'E'
#include <stdio.h>
#include <string.h>
#include "cfg.h"
int main(void){static char b[8192];struct cfg c;size_t n=fread(b,1,sizeof b,stdin);
return !(!cfg_parse(b,n,&c)&&c.e[1].has_sum_dtb&&c.e[1].has_sum_drop&&!strcmp(c.e[1].dtb,"/roms/test1/rom.dtb"));}
E
cc -Iloader $t/p.c loader/cfg.c -o $t/parse
$t/parse < $t/boot.cfg

fresh vendor_boot.img boot_gz.img
prep > $t/out; grep -q unpacked $t/out
fresh; printf 'timeout 9\ndefault rom\n' > $t/in/rom.conf
prep >/dev/null; rd cfg $t/boot.cfg $t/pre >/dev/null
grep -q 'timeout 9$' $t/boot.cfg; grep -q 'default rom$' $t/boot.cfg
fresh; echo 'tree abl' > $t/in/rom.conf; no prep
fresh vb_one; cp $d/vendor_boot.img $t/in/vendor_boot.img
prep > $t/out; grep -q 'the one in the folder' $t/out
fresh; echo junk > $t/in/dtbo.img; stops "not a dtbo.img" prep
fresh; echo nonsense > $t/in/rom.conf; stops rom.conf prep
fresh; cp $d/vb_one $t/in/vendor_boot.img; stops "no entry has" prep
fresh; cp $d/vb_noreserve $t/in/vendor_boot.img; stops "does not reserve firmware memory" prep
fresh vb_cut; no prep
# firmware memory the ROM's tree misses is reserved for it
fdt=$d/wide.dtb
fresh; prep > $t/out; grep -q '0x80100000-0x80300000' $t/out
echo "rom_dtb: ok"
