#!/system/bin/sh
# Root: sh space.sh NEW_MIB [IMAGE_FOLDER]
# Stops unless /data keeps 8 GiB free after NEW_MIB plus any missing test userdata, metadata and misc.
. "$(dirname "$0")/rom.sh"     # sets rom and romdir from SKY_ROM
need=$1
for spec in userdata_sky:$data_mib metadata:64 misc:4; do
    n=${spec%:*}
    ls /data/gsi/test/$rom/$n.img* >/dev/null 2>&1 && continue
    if [ -n "$2" ] && [ -f "$2/$n.img" ]; then need=$((need + ($(stat -c %s "$2/$n.img") + 1048575) / 1048576))
    else need=$((need + ${spec#*:})); fi
done
free=$(df -Pk /data | awk 'END{print int($4/1024)}')
[ -n "$free" ] && [ "$free" -ge $((need + 8192)) ] && exit 0
echo "STOP: /data has ${free:-?} MiB free; need $((need + 8192)) MiB (install $need + 8192 kept free)"
exit 1
