# remove_loader.sh against a fake slot
. tests/lib.sh
fx patch
mkdir -p $t/bin $t/dl
printf '#!/bin/sh\ncase $1 in ro.product.device) echo "${DEVICE:-sky}";; ro.boot.sky_loader) echo "$INTEST";; esac\n' > $t/bin/getprop
# BADWRITE=1: the first check after a write to the slot fails
cat > $t/bin/cmp <<E
#!/bin/sh
case "\$1" in *plain.img) [ -z "\$BADWRITE" ] || exit 1;; esac
exec $(command -v cmp) "\$@"
E
chmod +x $t/bin/*
stock=$t/patch/boot.img; slot=$t/slot
"$SKYTOOL" patch-boot $stock $t/loaded.img >/dev/null
export PATH=$t/bin:$PATH SKY_BOOT_DEV=$slot SKY_DL=$t/dl SKY_DROP=/dev/null TMPDIR=$t
remove() { sh tools/remove_loader.sh REMOVE; }
stops "cannot read" remove                                  # no slot: not "nothing to do"
cp $stock $slot; remove | grep -q "nothing to do"; same $slot $stock
# loaders before v0.2 have no record of what they replaced: a stock image is needed
"$SKYTOOL" patch-boot $stock $t/new.img >/dev/null; sed "s/SKYUNDO1/XXXXXXXX/" $t/new.img > $t/loaded.img
cp $t/loaded.img $slot; stops "no stock boot" remove; same $slot $t/loaded.img
cp $stock $t/dl/stock_boot.img
export DEVICE=other; stops "not sky" remove; unset DEVICE
export INTEST=rom; stops "test boot" remove; unset INTEST
export BADWRITE=1; stops "previous boot was put back" remove; unset BADWRITE; same $slot $t/loaded.img
remove >/dev/null; ! grep -q "SKY LOADER" $slot || die "the loader is still there"
cmp -n $((4096 + $(od -An -tu4 -j8 -N4 $stock))) $stock $slot || die "kernel differs from stock"
same $t/dl/boot_patched_saved.img $t/loaded.img
# v0.2: no stock image anywhere
rm -f $t/dl/*; cp $t/new.img $slot; remove | grep -q "its own record" || die "needs a stock image"
! grep -q "SKY LOADER" $slot; cmp -n $((4096 + $(od -An -tu4 -j8 -N4 $stock))) $stock $slot || die "record: kernel differs from stock"
# a kernel changed since then is refused
cp $t/new.img $slot; printf x | dd of=$slot bs=1 seek=9000 conv=notrunc 2>/dev/null; rm -f $t/dl/*; stops "no stock boot" remove
echo "remove loader: ok"
