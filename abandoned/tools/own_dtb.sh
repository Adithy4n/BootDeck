#!/data/data/com.termux/files/usr/bin/bash
# Owner runs in Termux from the unzipped repo (needs root, python, clang).
#   bash tools/own_dtb.sh rename rename the old entry test1 to rom in boot.cfg (run once)
#   bash tools/own_dtb.sh        give entry rom its own device tree
#   bash tools/own_dtb.sh other N M   rom has another kernel line (6.6): DTB N and overlay M
#                                     of ITS images (list: prepare_dtb.py ... --list)
#   bash tools/own_dtb.sh undo   back to ABL's tree
# Writes only to cust: roms/test1/rom.dtb and the dtb lines in multiboot/boot.cfg.
set -e
cd "$(dirname "$0")/.."
w=${OWN_DTB_WORK:-$HOME/own_dtb}
mkdir -p "$w"

cat > "$w/cust.sh" <<'EOF'
set -e
w=$2
mkdir -p /mnt/cust
mount -t ext4 /dev/block/by-name/cust /mnt/cust
trap 'cd /; sync; umount /mnt/cust' EXIT
d=/mnt/cust/roms/test1
c=/mnt/cust/multiboot/boot.cfg
if [ $1 = rename ]; then
    has() { grep -q "^[[:space:]]*entry[[:space:]][[:space:]]*$1[[:space:]]*\$" $c; }
    if ! has test1; then
        has rom && { echo "entry is already named rom"; exit 0; }
        echo "STOP: no entry test1 or rom in boot.cfg"; exit 1
    fi
    if has rom; then echo "STOP: boot.cfg has both test1 and rom"; exit 1; fi
    [ -f $c.before_rename ] || cp $c $c.before_rename
    s='[[:space:]][[:space:]]*\)test1\([[:space:]]*\)$/\1rom\2/'
    sed -e "s/^\([[:space:]]*entry$s" -e "s/^\([[:space:]]*default$s" -e "s/^\([[:space:]]*image_set$s" $c > $c.new
    mv $c.new $c; sync; cat $c; exit 0
fi
# the dtb lines are appended, so rom has to be the last entry
[ "$(grep '^ *entry ' $c | tail -n 1 | tr -d ' \t\r')" = entryrom ] || { echo "STOP: rom is not the last entry in boot.cfg (still named test1? run: own_dtb.sh rename)"; exit 1; }
case $1 in
get)  cp $d/vendor_boot.img "$w/vb.img"; cp $d/dtbo.img "$w/dtbo.img"; chmod 644 "$w/vb.img" "$w/dtbo.img" ;;
put|undo)
      [ -f $c.before_dtb ] || cp $c $c.before_dtb
      sed '/^ *sum_dtb /d; /^ *dtb /d; /^ *kernel /d; /# tree picked by hand:/d' $c > $c.new
      [ -z "$(tail -c1 $c.new)" ] || echo >> $c.new
      if [ $1 = put ]; then
          cp "$w/rom.dtb" $d/rom.dtb; sync; cmp "$w/rom.dtb" $d/rom.dtb
          cat "$w/dtb.cfg" >> $c.new
      fi
      mv $c.new $c; sync; cat $c ;;
esac
EOF
cust() { su -c "sh '$w/cust.sh' $1 '$w'"; }

if [ "$1" = rename ]; then cust rename; exit 0; fi
if [ "$1" = undo ]; then cust undo; echo "UNDONE: rom uses ABL's tree"; exit 0; fi
usage() { echo "usage: own_dtb.sh [rename | undo | other DTB OVERLAY]"; exit 1; }
other=
if [ "$1" = other ]; then
    [ $# = 3 ] || usage
    case $2$3 in *[!0-9]*) usage ;; esac
    other=1
else
    [ -z "$1" ] || usage
fi

cust get
bc=$(su -c "cat /proc/bootconfig" | tr -d '\000')
n=$(echo "$bc" | grep -a 'androidboot.dtb_idx' | tr -cd 0-9)
m=$(echo "$bc" | grep -a 'androidboot.dtbo_idx' | tr -cd 0-9)
list=$(python tools/prepare_dtb.py "$w/vb.img" "$w/dtbo.img" --list)
# trimmed images hold one pair; full images use the pair ABL picked
if [ "$(echo "$list" | grep -c '^DTB ')" = 1 ] && [ "$(echo "$list" | grep -c '^overlay ')" = 1 ]; then n=0; m=0; fi
# another ROM orders its images differently: ABL's indexes do not apply
if [ -n "$other" ]; then n=$2; m=$3; fi
[ -n "$n" ] && [ -n "$m" ] || { echo "STOP: no dtb_idx/dtbo_idx in /proc/bootconfig"; exit 1; }
rm -f "$w/rom.dtb"
python tools/prepare_dtb.py "$w/vb.img" "$w/dtbo.img" --dtb "$n" --dtbo "$m" -o "$w/rom.dtb" > "$w/prep.txt" ||
    { echo "STOP: could not prepare the tree"; exit 1; }
grep -E '^  (sum_)?dtb ' "$w/prep.txt" > "$w/dtb.cfg"
[ -z "$other" ] || echo "  kernel other" >> "$w/dtb.cfg"
cust put
[ -z "$other" ] || echo "WARNING: do NOT boot a different ROM yet. Init is not patched (T7): it would use your real super and /data."
echo "OWN DTB READY: boot rom"
