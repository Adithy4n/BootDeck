# push_cust.sh: a set that did not copy whole must leave no boot.cfg, so the loader boots the main ROM
. tests/lib.sh
mkdir -p $t/bin $t/cust $t/set
sed "s#/mnt/cust#$t/cust#g" tools/push_cust.sh > $t/push.sh
cp tools/rom.sh $t/
for n in mount umount; do printf '#!/bin/sh\nexit 0\n' > $t/bin/$n; done
# BADCOPY=NAME: the copy of that file is cut short without an error
printf '#!/bin/sh\n%s "$@" || exit 1\n[ -z "$BADCOPY" ] || for f in %s/cust/roms/test1/$BADCOPY %s/cust/multiboot/$BADCOPY; do [ ! -f $f ] || : > $f; done\n' \
    "$(command -v cp)" $t $t > $t/bin/cp
chmod +x $t/bin/*
files="boot.img vendor_boot.img dtbo.img rom.dtb main.drop boot.cfg"
for f in $files; do echo "new $f" > $t/set/$f; done
push() { PATH=$t/bin:$PATH sh $t/push.sh $t/set; }
old() { rm -f $t/set/new.cfg $t/set/others.cfg; rm -rf $t/cust; mkdir -p $t/cust/multiboot $t/cust/roms/test1 $t/cust/keep; echo old > $t/cust/multiboot/boot.cfg; }
old; push >/dev/null
for f in boot.img vendor_boot.img dtbo.img rom.dtb main.drop; do same $t/set/$f $t/cust/roms/test1/$f; done
same $t/set/boot.cfg $t/cust/multiboot/boot.cfg
[ -d $t/cust/keep ] || die "another folder on cust was removed"
for f in dtbo.img vendor_boot.img boot.cfg.new; do
    old; export BADCOPY=$f; no push; unset BADCOPY
    [ ! -e $t/cust/multiboot/boot.cfg ] || die "boot.cfg is there after a bad copy of $f"
done
old; rm $t/set/dtbo.img; stops "missing" push
[ "$(cat $t/cust/multiboot/boot.cfg)" = old ] || die "cust was changed for an incomplete set"
echo "SKY LOADER" > $t/set/boot.img; echo x > $t/set/dtbo.img; stops "already patched" push
echo "push cust: ok"
