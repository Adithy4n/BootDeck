#!/bin/sh
# Build the Termux package on a PC or in CI.
# usage: sh termux/build-deb.sh VERSION IMGTOOL RIPPER LPTOOLS_DIR OUTDIR   (ARM64 binaries)
# SKYTOOL_BIN=path/to/skytool is required.
set -eu
[ $# = 5 ] || { echo "usage: build-deb.sh VERSION IMGTOOL RIPPER LPTOOLS_DIR OUTDIR"; exit 1; }
ver=$1; imgtool=$2; ripper=$3; lp=$4
mkdir -p "$5"
out=$(cd "$5" && pwd)
repo=$(cd "$(dirname "$0")/.." && pwd)
[ -f "$imgtool" ] && [ -f "$ripper" ] || { echo "STOP: imgtool or ripper is missing"; exit 1; }
sky=${SKYTOOL_BIN:-}
[ -f "$sky" ] || { echo "STOP: set SKYTOOL_BIN to the skytool binary"; exit 1; }
for t in lpmake lpunpack lpadd; do [ -f "$lp/$t" ] || { echo "STOP: $lp/$t is missing"; exit 1; }; done

umask 022
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"
prefix=$root/data/data/com.termux/files/usr
share=$prefix/share/sky-sandbox
mkdir -p "$root/DEBIAN" "$prefix/bin" "$share/tools" "$share/loader" "$share/devices" \
    "$share/config" "$share/third_party/pipa_bootloader"

install -m 755 "$imgtool" "$prefix/bin/imgtool"
install -m 755 "$ripper" "$prefix/bin/aera-otaripper"
for t in lpmake lpunpack lpadd; do install -m 755 "$lp/$t" "$prefix/bin/$t"; done
install -m 755 "$repo/termux/sky-sandbox" "$prefix/bin/sky-sandbox"
# same layout as the repo: the scripts find each other by relative path
cp "$repo"/tools/*.sh "$repo"/tools/*.c "$share/tools/"
cp "$repo"/loader/*.c "$repo"/loader/*.h "$share/loader/"
# DEVICE=NAME: only that phone. sky_flash.sh reads the loader build from stub.bin and compiles merge_dt with loader.h
case ${DEVICE:-all} in all) set -- "$repo"/devices/*/ ;; *) set -- "$repo/devices/$DEVICE/" ;; esac
for d; do [ -f "${d}stub.bin" ] || { echo "STOP: no such device: $d"; exit 1; }; cp -r "${d%/}" "$share/devices/"; done
install -m 755 "$sky" "$prefix/bin/skytool"
cp "$repo"/config/*.cfg "$share/config/"
cp -r "$repo/third_party/pipa_bootloader/libfdt" "$share/third_party/pipa_bootloader/"   # sky_flash.sh compiles merge_dt with it
cp "$repo/LICENSE" "$share/LICENSE"
cp "$repo/ripper/source/LICENSE" "$share/LICENSE.otaripper"

cat > "$root/DEBIAN/control" <<CONTROL
Package: sky-sandbox
Version: $ver
Architecture: aarch64
Maintainer: sky-sandbox
Installed-Size: $(du -sk "$root/data" | cut -f1)
Depends: bash
Recommends: clang
Description: Second AOSP ROM tools for Xiaomi sky and pipa (needs root, experimental)
CONTROL

dpkg-deb --root-owner-group -Zxz --build "$root" "$out/sky-sandbox_${ver}_aarch64.deb"
