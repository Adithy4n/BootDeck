# Root, from the MAIN ROM: sh magisk.sh ZIP check | magisk | unmagisk      (SKY_ROM=NAME, default rom)
# Puts our Magisk build (.github/workflows/build-magisk.yml) into that ROM's boot.img on cust, or takes it out again.
# Takes only a zip that holds our mark, SKYMAGISK. The mark stops mix-ups (the official Magisk would write to real
# partitions); it is no signature, so it does not prove who made the zip.
# The work is done by update-binary, the same script the recovery zip runs: here our own copy, not the zip's.
here=$(cd "$(dirname "$0")" && pwd)
. "$here/rom.sh"     # sets rom and romdir from SKY_ROM
die() { echo "STOP: $*"; exit 1; }
zip=$1
case $2 in check|magisk|unmagisk) ;; *) die "usage: magisk.sh ZIP check|magisk|unmagisk" ;; esac
[ -f "$zip" ] || die "no Magisk zip. This app was built without one: pick sky-magisk-*.zip from Build all"
mark=$(unzip -p "$zip" SKYMAGISK 2>/dev/null) || mark=
case $mark in "sky-sandbox magisk 1 "*) ;; *) die "this is not our Magisk zip. Use sky-magisk-*.zip from Build all or Build Magisk" ;; esac
unzip -tq "$zip" >/dev/null 2>&1 || die "the Magisk zip is damaged"
echo "Magisk ${mark##* } (sky build)"
[ "$2" != check ] || exit 0
w=${SKY_WORK:-$here/magisk_work}
rm -rf "$w"; mkdir -p "$w" || die "cannot make a work folder"
trap 'rm -rf "$w"' EXIT
unzip -q -o "$zip" bin/busybox -d "$w" && chmod 755 "$w/bin/busybox" || die "cannot unpack busybox"
# the patcher goes by the zip's name; busybox's own shell, as Magisk itself uses
patcher=$here/update-binary
[ -f "$patcher" ] || patcher=$here/../magisk/recovery/update-binary     # run from the repo
[ -f "$patcher" ] || die "update-binary is missing"
name=sky-magisk.zip
[ "$2" != unmagisk ] || name=uninstall.zip
ln -s "$zip" "$w/$name"
SKY_APP=1 SKY_TMP=$w ASH_STANDALONE=1 "$w/bin/busybox" sh "$patcher" 3 1 "$w/$name"
