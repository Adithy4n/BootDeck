# Two dualbooted ROMs on one fake cust: install, rename, boot once, erase. No phone, no root.
. tests/lib.sh
mkdir -p $t/bin $t/cust $t/set $t/data $t/meta $t/rtc
for s in push_cust uninstall rename menu boot_once rom space; do
    sed "s#/mnt/cust#$t/cust#g; s#/data/gsi#$t/data#g; s#/metadata/gsi#$t/meta#g" tools/$s.sh > $t/$s.sh
done
for n in mount umount; do printf '#!/bin/sh\nexit 0\n' > $t/bin/$n; done
printf '#!/bin/sh\ncase $1 in ro.product.device) echo sky;; ro.boot.sky_loader) echo "$INTEST";; *) echo _a;; esac\n' > $t/bin/getprop
printf '#!/bin/sh\ncase $1 in which) [ -n "$OLD" ] || echo test/$SKY_ROM;; unmap) ;; *) rm -f %s/data/test/$SKY_ROM/$2.img;; esac\n' $t > $t/imgtool
chmod +x $t/bin/* $t/imgtool; export PATH=$t/bin:$PATH
cfg=$t/cust/multiboot/boot.cfg
install() { # NAME TITLE
    for f in boot.img vendor_boot.img dtbo.img rom.dtb main.drop; do echo "$1 $f" > $t/set/$f; done
    SKY_ROM=$1 "$SKYTOOL" cfg new config/boot.cfg "$2" $t/set/boot.cfg
    SKY_ROM=$1 sh $t/push_cust.sh $t/set >/dev/null || return 1
    mkdir -p $t/data/test/$1 $t/meta/test/$1; touch $t/data/test/$1/super.img
}
roms() { "$SKYTOOL" cfg list $cfg | tr '\n' ','; }
install rom rom; install lineage "Lineage 24"
[ "$(roms)" = "rom rom,lineage Lineage_24," ] || die "list: $(roms)"
[ "$(cat $t/cust/roms/test1/boot.img)" = "rom boot.img" ] || die "the first ROM was overwritten"
[ "$(cat $t/cust/roms/lineage/boot.img)" = "lineage boot.img" ]
# the loader's own parser takes the file and shows the title with spaces
printf '#include <stdio.h>\n#include "cfg.h"\nint main(int n,char**v){static char b[9999];struct cfg c;FILE*f=fopen(v[1],"r");int k=fread(b,1,sizeof b,f);\nif(cfg_parse(b,k,&c))return 1;for(int i=0;i<c.n;i++)printf("%%s=%%s;",c.e[i].name,c.e[i].image_set);return 0;}\n' > $t/p.c
cc -Iloader loader/cfg.c $t/p.c -o $t/p
[ "$($t/p $cfg)" = "main=;rom=rom;lineage=Lineage 24;" ] || die "loader: $($t/p $cfg)"

SKY_ROM=lineage sh $t/rename.sh "My ROM" >/dev/null
cp $cfg $t/keep; SKY_ROM=lineage no sh $t/rename.sh "bad#name"; same $cfg $t/keep
install lineage other                       # a reflash keeps the name
[ "$(roms)" = "rom rom,lineage My_ROM," ] || die "reflash: $(roms)"
for bad in ../x main test1 A 'a b'; do SKY_ROM=$bad no sh $t/push_cust.sh $t/set; SKY_ROM=$bad no "$SKYTOOL" cfg list $cfg; done
same $cfg $t/keep

# the menu's time and default
sh $t/menu.sh 2 lineage >/dev/null
[ "$("$SKYTOOL" cfg menu $cfg)" = "2 lineage" ] || die "menu: $("$SKYTOOL" cfg menu $cfg)"
[ "$($t/p $cfg)" = "main=;rom=rom;lineage=My ROM;" ] || die "the loader refuses the new menu"
cp $cfg $t/keep; for bad in '99 rom' 'x rom' '5 nope' '5'; do no sh $t/menu.sh $bad; done; same $cfg $t/keep
install lineage other; [ "$("$SKYTOOL" cfg menu $cfg)" = "2 lineage" ] || die "a reflash changed the menu"

# a copy that fails takes only its own ROM out of the menu
printf '#!/bin/sh\n%s "$@"\ncase "$*" in *vendor_boot*) : > %s/cust/roms/lineage/boot.img;; esac\n' "$(command -v cp)" $t > $t/bin/cp; chmod +x $t/bin/cp
no install lineage x; rm $t/bin/cp
[ "$(roms)" = "rom rom," ] || die "after a bad copy: $(roms)"
install lineage "Lineage 24"

# no room: nothing is touched
printf '#!/bin/sh\necho h; echo "d 0 0 100 0%% /"\n' > $t/bin/df; chmod +x $t/bin/df; cp $cfg $t/keep
SKY_ROM=third "$SKYTOOL" cfg new config/boot.cfg x $t/set/boot.cfg
SKY_ROM=third stops "STOP: cust has" sh $t/push_cust.sh $t/set; same $cfg $t/keep; rm $t/bin/df
SKY_ROM=third sh $t/push_cust.sh $t/set check >/dev/null; same $cfg $t/keep; [ ! -e $t/cust/roms/third ] || die "check wrote"

# boot once
export SKY_BOOT_DEV=$t/boot SKY_RTC=$t/rtc SKY_REBOOT="touch $t/rebooted"
echo "rtc-pm8xxx c42d000.qcom" > $t/rtc/name; echo 46222385 > $t/rtc/since_epoch
once() { SKY_ROM=${1:-lineage} sh $t/boot_once.sh REBOOT; }
echo "SKY LOADER v0.1" > $t/boot; stops "needs a newer loader" once
echo none > $t/boot; stops "not installed" once
echo "SKY LOADER v0.14" > $t/boot
stops "nope is not in boot.cfg" once nope
INTEST=rom; export INTEST; stops "test boot" once; unset INTEST
echo rtc-other > $t/rtc/name; stops "not the PMIC" once; echo rtc-pm8xxx > $t/rtc/name
[ ! -e $t/rebooted ] && [ ! -e $t/cust/multiboot/once ] || die "once: wrote or restarted"
once >/dev/null; [ -e $t/rebooted ]
[ "$(cat $t/cust/multiboot/once)" = "SKYONCE2 lineage 46222385 46222475" ] || die "once: $(cat $t/cust/multiboot/once)"

# boot.cfg cannot be written (cust full): nothing is erased, no ROM is lost
mkdir $cfg.new; cp $cfg $t/keep
SKY_ROM=lineage stops "nothing was erased" sh $t/uninstall.sh $t/imgtool ERASE; same $cfg $t/keep
[ -f $t/cust/roms/lineage/boot.img ] && [ -f $t/data/test/lineage/super.img ] || die "erased without a new boot.cfg"
rmdir $cfg.new
OLD=1; export OLD; SKY_ROM=lineage stops "too old" sh $t/uninstall.sh $t/imgtool ERASE; unset OLD; same $cfg $t/keep

# erase one, then the other
SKY_ROM=lineage sh $t/uninstall.sh $t/imgtool ERASE >/dev/null
[ "$(roms)" = "rom rom," ] && [ -f $t/cust/roms/test1/boot.img ] && [ -f $t/data/test/rom/super.img ] || die "erase took too much"
[ ! -e $t/cust/roms/lineage ] && [ ! -e $t/data/test/lineage ] || die "erase left files"
sh $t/uninstall.sh $t/imgtool ERASE >/dev/null
[ ! -e $t/cust/multiboot ] && [ ! -e $t/cust/roms ] || die "last erase left files"
echo "multi: ok"
