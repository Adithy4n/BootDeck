#!/bin/sh
# Copies shared files from the main repo into app/. "sh app/sync.sh check" only compares.
cd "$(dirname "$0")/.." || exit 1
rc=0
for pair in tools/flash_loader.sh:sky \
            tools/push_cust.sh:sky tools/change_init.sh:sky tools/remove_loader.sh:sky tools/space.sh:sky tools/rom.sh:sky tools/rename.sh:sky tools/menu.sh:sky tools/boot_once.sh:sky tools/uninstall.sh:sky tools/wipe_cust.sh:sky tools/magisk.sh:sky magisk/recovery/update-binary:sky tools/format.sh:sky tools/vendor_ext4.sh:sky \
            config/boot.cfg:sky installer/imgtool.cpp:imgtool \
            .github/workflows/build-imgtool.yml:.github/workflows; do
    f=${pair%:*}; to=app/${pair#*:}/${f##*/}
    if [ "$1" = check ]; then cmp -s "$f" "$to" || { echo "out of date: $to (run: sh app/sync.sh)"; rc=1; }
    else cp "$f" "$to"; fi
done
exit $rc
