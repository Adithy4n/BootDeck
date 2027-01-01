#!/bin/sh
# change_init.sh and remove_loader.sh on fake cust and boot files. Run from the repo root.
. tests/lib.sh
fx change
mkdir -p "$t/bin" "$t/cust/roms/test1" "$t/cust/multiboot" "$t/dl" "$t/tmp"
printf '#!/bin/sh\n[ "$1" = ro.product.device ] && echo sky\n[ "$1" = ro.boot.sky_loader ] && echo "$FAKE_TEST"\ntrue\n' > "$t/bin/getprop"
printf '#!/bin/sh\ntrue\n' > "$t/bin/mount"; cp "$t/bin/mount" "$t/bin/umount"
chmod +x "$t"/bin/*
export PATH="$t/bin:$PATH" SKY_NO_SU=1 SKY_CUST="$t/cust" TMPDIR="$t/tmp" FAKE_TEST=
cp $t/change/boot.img "$t/cust/roms/test1/boot.img"; cp $t/change/boot.cfg "$t/cust/multiboot/boot.cfg"
cp $t/change/new $t/change/notsky $t/change/slot.img $t/; cp $t/change/stock_boot.img $t/dl/
c=$t/cust
cp "$c/roms/test1/boot.img" "$t/orig.img"
sh tools/change_init.sh "$t/new" check >/dev/null; cmp "$t/orig.img" "$c/roms/test1/boot.img"
! sh tools/change_init.sh "$t/notsky" >/dev/null 2>&1
! sh tools/change_init.sh "$t/missing" >/dev/null 2>&1
! FAKE_TEST=rom sh tools/change_init.sh "$t/new" >/dev/null 2>&1
cmp "$t/orig.img" "$c/roms/test1/boot.img"
sh tools/change_init.sh "$t/new" >/dev/null
! cmp -s "$t/orig.img" "$c/roms/test1/boot.img"
grep -q 'sum_kernel   11111111' "$c/multiboot/boot.cfg"
! grep -q 22222222 "$c/multiboot/boot.cfg"
same "$c/roms/test1/boot.img" $t/change/want.img; same "$c/multiboot/boot.cfg" $t/change/want.cfg
# cut-short image on cust: refused, untouched
head -c 9000 "$t/orig.img" > "$c/roms/test1/boot.img"; cp "$c/roms/test1/boot.img" "$t/cut"
! sh tools/change_init.sh "$t/new" >/dev/null 2>&1; cmp "$t/cut" "$c/roms/test1/boot.img"

export SKY_DL="$t/dl" SKY_BOOT_DEV="$t/part" SKY_DROP=/dev/null
cp "$t/slot.img" "$t/part"
! sh tools/remove_loader.sh >/dev/null 2>&1; cmp "$t/slot.img" "$t/part"
mv "$t/dl/stock_boot.img" "$t/stock"
! sh tools/remove_loader.sh REMOVE >/dev/null 2>&1; cmp "$t/slot.img" "$t/part"
mv "$t/stock" "$t/dl/stock_boot.img"
sh tools/remove_loader.sh REMOVE >/dev/null 2>&1
! grep -q "SKY LOADER" "$t/part"; cmp "$t/slot.img" "$t/dl/boot_patched_saved.img"
sh tools/remove_loader.sh REMOVE | grep -q "nothing to do"
echo "change init / remove loader: ok"
