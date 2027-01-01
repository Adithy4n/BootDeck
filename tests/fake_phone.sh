# A fake test super with fake getprop, imgtool, device-mapper and mount. Source after lib.sh.
fx vlog
NAMES="vendor_a system_a system_ext_a product_a odm_a"
POL=etc/selinux/precompiled_sepolicy
CTX='/vendor(/.*)?  u:object_r:vendor_file:s0'
MISC='/dev/block/mapper/misc u:object_r:misc_block_device:s0'
script() { printf '#!/bin/sh\n%s\n' "$2" > $c/bin/$1; chmod +x $c/bin/$1; }
# options: ODM=1 PLAT=xx BROKEN=1 DEVICE=other REAL=1
new_case() {
    c=$t/case; rm -rf $c; mkdir -p $c/bin
    parts=$c/parts
    for n in $NAMES; do mkdir -p $parts/$n; done
    mkdir -p $parts/vendor_a/etc/selinux $parts/system_a/system/etc/selinux
    pol=$parts/vendor_a/$POL; odmpol=$parts/odm_a/$POL; ctx=$parts/vendor_a/etc/selinux/vendor_file_contexts
    printf POLICY > $pol; echo aa > $pol.plat_sepolicy_and_mapping.sha256
    echo "${PLAT:-aa}" > $parts/system_a/system/etc/selinux/plat_sepolicy_and_mapping.sha256
    if [ -n "${ODM:-}" ]; then
        mkdir -p $parts/odm_a/etc/selinux
        printf ODMPOL > $odmpol; echo aa > $odmpol.plat_sepolicy_and_mapping.sha256
    fi
    printf '%s\n' "$CTX" > $ctx
    dev=mapper/userdata_sky; [ -z "${REAL:-}" ] || dev=by-name/userdata
    echo "/dev/block/$dev /data f2fs a b" > $parts/vendor_a/etc/fstab.qcom
    if [ -n "${BROKEN:-}" ]; then cp $t/vlog/super_broken $c/super; else cp $t/vlog/super $c/super; fi
    offs= i=0
    for n in $NAMES; do offs="$offs $(( (2048 + i * 8) * 512 ))) n=$n;;"; i=$((i + 1)); done
    script getprop "case \$1 in ro.product.device) echo ${DEVICE:-sky};; esac"
    script imgtool "echo \"\$*\" >> $c/calls; [ \"\$1\" != map ] || echo $c/super"
    script dm "[ \"\$1\" = create ] || exit 0
case \$4 in $offs esac
echo $parts/\$n"
    script mount '[ -z "$BADMOUNT" ] || { echo "mount: I/O error" >&2; exit 1; }
case "$EROFSODM $2 $5" in "1 ext4 "*/odm_a) echo "mount: wrong fs type" >&2; exit 1;; esac
for a; do s=$d; d=$a; done; cp -a "$s/." "$d/"; echo "$s" > "$d.src"'
    script umount 's=$(cat "$1.src"); rm -rf "$s"; cp -a "$1" "$s"; rm -rf "$1" "$1.src"; mkdir "$1"'
    export SKY_DM=$c/bin/dm SKY_PATH=$c/bin:/usr/bin:/bin WORK=$c/work
}
is() { [ "$(cat $1)" = "$2" ] || die "$1: wanted '$2', got '$(cat $1)'"; }
