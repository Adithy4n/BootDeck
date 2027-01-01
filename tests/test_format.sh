# format.sh with a fake imgtool; paths are rewritten into a temp folder.
. tests/lib.sh
real=$SKYTOOL
mkdir -p $t/bin $t/data/test/rom
for s in format space rom; do sed "s#/data/gsi#$t/data#g" $root/tools/$s.sh > $t/$s.sh; done
printf '#!/bin/sh\ncase $1 in ro.product.device) echo sky;; *) echo "$SKY";; esac\n' > $t/bin/getprop
printf '#!/bin/sh\necho h; echo "d 0 0 $((${FREE:-40000} * 1024)) 0%% /data"\n' > $t/bin/df
cat > $t/imgtool <<EOT
#!/bin/sh
case \$1 in
delete) rm $t/data/test/rom/\$2.img ;;
create) [ ! -e $t/data/test/rom/\$2.img ] && echo "blank \$3" > $t/data/test/rom/\$2.img ;;
esac
EOT
chmod +x $t/bin/* $t/imgtool; export PATH=$t/bin:$PATH
unset SKYTOOL
no() { if "$@" >/dev/null; then echo "should have failed: $*"; exit 1; fi; }
d=$t/data/test/rom
no sh $t/format.sh $t/imgtool FORMAT                    # no test ROM
echo super > $d/super.img; echo old > $d/userdata_sky.img; echo old > $d/metadata.img
no sh $t/format.sh $t/imgtool yes
SKY=rom no sh $t/format.sh $t/imgtool FORMAT            # inside the test boot
[ "$(cat $d/userdata_sky.img)" = old ]
sh $t/format.sh $t/imgtool FORMAT >/dev/null
[ "$(cat $d/super.img)" = super ]
[ "$(cat $d/userdata_sky.img)" = "blank 8192" ]
[ "$(cat $d/metadata.img)" = "blank 64" ]
[ "$(cat $d/misc.img)" = "blank 4" ]
FREE=90000 SKY_DATA_MIB=32768 sh $t/format.sh $t/imgtool FORMAT >/dev/null
[ "$(cat $d/userdata_sky.img)" = "blank 32768" ] || die "the chosen data size was not used"
for bad in 1024 99999 x 0 08192 999999999999; do SKY_DATA_MIB=$bad no sh $t/format.sh $t/imgtool FORMAT; done
[ "$(cat $d/userdata_sky.img)" = "blank 32768" ] || die "a bad size changed the data"
FREE=30000 SKY_DATA_MIB=65536 no sh $t/format.sh $t/imgtool FORMAT
[ "$(cat $d/userdata_sky.img)" = "blank 32768" ] || die "no room, but the data is gone"
FREE=100 no sh $t/format.sh $t/imgtool FORMAT           # no space: stops, can be run again
sh $t/format.sh $t/imgtool FORMAT >/dev/null
[ -f $d/userdata_sky.img ]

# with a readable fstab: fake cust, fstab reader, mkfs and map
printf '#!/bin/sh\nexit 0\n' > $t/bin/mount; cp $t/bin/mount $t/bin/umount
printf '#!/bin/sh\necho "data f2fs yes"; echo "metadata $FS yes"\n' > $t/fake_skytool
printf '#!/bin/sh\nfor a; do dev=$a; done\n[ -z "$FAIL" ] && echo ext4 > "$dev"\n' > $t/mke2fs
sed -i "s#^case \$1 in#case \$1 in\nmap) echo $d/\$2.img ;;\nunmap-image) ;;#" $t/imgtool
chmod +x $t/bin/* $t/fake_skytool $t/mke2fs; export SKYTOOL=$t/fake_skytool MKE2FS=$t/mke2fs
echo old > $d/metadata.img
FS=xfs sh $t/format.sh $t/imgtool FORMAT >/dev/null   # unknown type: left blank
[ "$(cat $d/metadata.img)" = "blank 64" ]
FS=ext4 sh $t/format.sh $t/imgtool FORMAT >/dev/null
[ "$(cat $d/metadata.img)" = ext4 ]
[ "$(cat $d/userdata_sky.img)" = "blank 8192" ]
FS=ext4 FAIL=1 sh $t/format.sh $t/imgtool FORMAT >/dev/null
[ "$(cat $d/metadata.img)" = "blank 64" ]
echo keep > $d/userdata_sky.img; echo blank > $d/metadata.img
FS=ext4 sh $t/format.sh $t/imgtool FIRST >/dev/null      # first install: only metadata
[ "$(cat $d/userdata_sky.img)" = keep ]
[ "$(cat $d/metadata.img)" = ext4 ]
# the real rom-fstab
SKYTOOL=$real
fx fstab
[ "$("$SKYTOOL" rom-fstab $t/fstab/vendor_boot.img)" = "data f2fs yes
metadata ext4 yes
shared /mnt/vendor/persist" ] || die "rom-fstab output"
echo "format: ok"
