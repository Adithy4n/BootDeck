# uninstall.sh and space.sh on fake partitions; paths are rewritten into a temp folder.
set -e
root=$(cd "$(dirname "$0")/.." && pwd); t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
mkdir -p $t/bin $t/dl $t/cust $t/data $t/meta
for s in uninstall space rom; do
    sed "s#/dev/block/by-name/boot#$t/boot#; s#/sdcard/Download#$t/dl#; s#/mnt/cust#$t/cust#g; s#/data/gsi#$t/data#g; s#/metadata/gsi#$t/meta#g; s#/proc/sys/vm/drop_caches#/dev/null#" $root/tools/$s.sh > $t/$s.sh
done
printf '#!/bin/sh\ncase $1 in ro.product.device) echo sky;; ro.boot.slot_suffix) echo _a;; *) echo "$SKY";; esac\n' > $t/bin/getprop
printf '#!/bin/sh\necho 4096\n' > $t/bin/blockdev
printf '#!/bin/sh\nexit 0\n' > $t/bin/mount; cp $t/bin/mount $t/bin/umount
printf '#!/bin/sh\n[ $1 = unmap ] || rm -f %s/data/test/rom/$2.img\n' $t > $t/imgtool
printf '#!/bin/sh\necho h; echo "d 0 0 $((FREE * 1024)) 0%% /data"\n' > $t/bin/df
chmod +x $t/bin/* $t/imgtool; export PATH=$t/bin:$PATH
image() { { printf 'ANDROID!'; printf '\0\0\0\0\0\0\0\0'; printf "$2"; printf "$3"; } > $1; truncate -s 4096 $1; }
setup() {
    mkdir -p $t/cust/multiboot $t/cust/roms/test1 $t/cust/keep $t/data/test/rom $t/meta/test/rom
    touch $t/data/test/rom/super.img; image $t/boot_a OSV1 "SKY LOADER B18"; rm -f $t/dl/*
}
no() { if "$@" >/dev/null; then echo "should have failed: $*"; exit 1; fi; }
setup
cp $t/boot_a $t/boot_orig
SKY=rom no sh $t/uninstall.sh $t/imgtool ERASE               # inside the test boot
no sh $t/uninstall.sh $t/imgtool yes
sh $t/uninstall.sh $t/imgtool ERASE >/dev/null 2>&1
cmp $t/boot_a $t/boot_orig                                   # boot slot untouched
[ ! -e $t/cust/multiboot ] && [ ! -e $t/cust/roms ] && [ -d $t/cust/keep ] && [ ! -e $t/data/test/rom ]
sh $t/uninstall.sh $t/imgtool ERASE >/dev/null               # running twice is fine
FREE=20000 sh $t/space.sh 1000
FREE=17000 no sh $t/space.sh 1000
echo "uninstall: ok"
