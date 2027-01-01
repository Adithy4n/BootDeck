# Fake cust (real ext4 from mke2fs), device tree and bootconfig for test_stub.c. usage: sh tests/mkfixtures.sh OUT
set -e
out=$1
tar xzf tests/fixtures.tar.gz -C "$out" stub
mv "$out"/stub/* "$out/"
for v in "$out"/var/*; do
    name=${v##*/}
    cp "$v/boot.cfg" "$out/tree/multiboot/boot.cfg"
    cp "$v/rom.dtb" "$out/tree/roms/test1/rom.dtb"
    mkfs.ext4 -q -b 4096 -d "$out/tree" "$out/$name.img" 64M
done
cp "$out/var/cust/boot.cfg" "$out/tree/multiboot/boot.cfg"
cp "$out/var/cust/rom.dtb" "$out/tree/roms/test1/rom.dtb"

# notes for one boot (tools/boot_once.sh); all but the first are bad
once() {
    printf "$2" > "$out/tree/multiboot/once"
    mkfs.ext4 -q -b 4096 -d "$out/tree" "$out/$1.img" 64M
    rm "$out/tree/multiboot/once"
}
once cust_once 'SKYONCE2 rom 1000 1060\n'
once cust_once_long 'SKYONCE2 rom 1000 9000\n'
once cust_once_name 'SKYONCE2 ro 1000 1060\n'
once cust_once_junk 'SKYONCE2 rom 1000'
once cust_once_big 'SKYONCE2 rom 1000 99999999999\n'

cp "$out/var/cust_own/boot.cfg" "$out/tree/multiboot/boot.cfg"
once cust_once_direct 'SKYONCE2 rom 1000 1060\n'
cp "$out/var/cust/boot.cfg" "$out/tree/multiboot/boot.cfg"

# The same set as pipa has it
: boot header v3, bootconfig unused. 4.19 has no EFI header and a text offset.
poke() { printf "$3" | dd of="$out/tree/roms/test1/$1" bs=1 seek="$2" conv=notrunc 2>/dev/null; }
cp "$out/var/cust_own/boot.cfg" "$out/tree/multiboot/boot.cfg"
cp "$out/var/cust_own/rom.dtb" "$out/tree/roms/test1/rom.dtb"
poke boot.img 40 '\003'
poke vendor_boot.img 8 '\003'
mkfs.ext4 -q -b 4096 -d "$out/tree" "$out/pipa_612.img" 64M
cp "$out/tree/multiboot/boot.cfg" "$out/own.cfg"; cp "$out/var/cust/boot.cfg" "$out/tree/multiboot/boot.cfg"
once pipa_once 'SKYONCE2 rom 1000 1060\n'
mv "$out/own.cfg" "$out/tree/multiboot/boot.cfg"
poke boot.img 4096 '\000\010\000\024\000\000\000\000\000\000\010\000'
mkfs.ext4 -q -b 4096 -d "$out/tree" "$out/pipa_419.img" 64M
