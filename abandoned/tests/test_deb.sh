# Builds the Termux package with fake binaries and runs the launcher on the unpacked files.
set -e
if ! command -v dpkg-deb >/dev/null; then echo "deb test skipped: no dpkg-deb"; exit 0; fi
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
echo fake >"$t/imgtool"; echo fake >"$t/ripper"
mkdir "$t/lp"; for n in lpmake lpunpack lpadd; do echo fake >"$t/lp/$n"; done
printf '#!/bin/sh\necho "skytool $*"\n' >"$t/skytool"
if sh termux/build-deb.sh 0.0.1 "$t/imgtool" "$t/ripper" "$t/lp" "$t/out" >/dev/null; then echo "built without skytool"; exit 1; fi
export SKYTOOL_BIN="$t/skytool"
sh termux/build-deb.sh 0.0.1 "$t/imgtool" "$t/ripper" "$t/lp" "$t/out" >/dev/null
dpkg-deb -x "$t/out/sky-sandbox_0.0.1_aarch64.deb" "$t/x"
u=$t/x/data/data/com.termux/files/usr
[ -x "$u/bin/imgtool" ] && [ -x "$u/bin/aera-otaripper" ] && [ -x "$u/bin/sky-sandbox" ] && [ -x "$u/bin/lpmake" ] && [ -x "$u/bin/lpunpack" ]
[ -x "$u/bin/skytool" ] && [ -f "$u/share/sky-sandbox/devices/sky/stub.bin" ] && [ -f "$u/share/sky-sandbox/devices/pipa/loader.h" ]
[ -z "$(find "$u/share" -name '*.py')" ] || { echo "Python in the package"; exit 1; }
! dpkg-deb -f "$t/out/sky-sandbox_0.0.1_aarch64.deb" Depends | grep -q python
run() { SKYTOOL= SKY_SHARE=$u/share/sky-sandbox PREFIX=$u HOME=/h sh "$u/bin/sky-sandbox" "$@"; }
run | grep -qx sky_rip.py
[ "$(run sky_rip.py a b)" = "skytool sky-rip a b" ]
[ "$(run sky_dm.py remove x)" = "skytool dm remove x" ]
[ "$(run unloader.py)" = "skytool unloader /h/slot.img /h/boot.img /h/boot_now.img" ]
if run nothing.py >/dev/null; then echo "unknown script accepted"; exit 1; fi
if run nothing.sh >/dev/null; then echo "unknown script accepted"; exit 1; fi
if sh termux/build-deb.sh 0.0.1 "$t/missing" "$t/ripper" "$t/lp" "$t/out" >/dev/null; then echo "missing binary accepted"; exit 1; fi
# one device: only its folder goes in, and an unknown one stops
DEVICE=pipa sh termux/build-deb.sh 0.0.2 "$t/imgtool" "$t/ripper" "$t/lp" "$t/out" >/dev/null
dpkg-deb -x "$t/out/sky-sandbox_0.0.2_aarch64.deb" "$t/y"
[ "$(ls "$t/y/data/data/com.termux/files/usr/share/sky-sandbox/devices")" = pipa ] || { echo "the pipa package holds other devices"; exit 1; }
if DEVICE=nope sh termux/build-deb.sh 0.0.3 "$t/imgtool" "$t/ripper" "$t/lp" "$t/out" >/dev/null; then echo "unknown device accepted"; exit 1; fi
echo "deb: ok"
