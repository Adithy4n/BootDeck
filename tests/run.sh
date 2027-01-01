# All PC tests. usage (from the repo root): sh tests/run.sh
# Uses $SKYTOOL, or builds skytool with cargo. Needs gcc and mkfs.ext4.
set -e
for d in devices/*/; do [ -f "${d}stub.bin" ] || { echo "STOP: no ${d}stub.bin: run loader/build_stub.sh first (needs the NDK in PATH)"; exit 1; }; done
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
if [ -z "${SKYTOOL:-}" ]; then
    cargo build --release --locked --manifest-path skytool/Cargo.toml
    SKYTOOL=$PWD/skytool/target/release/skytool
fi
[ -x "$SKYTOOL" ] || { echo "STOP: $SKYTOOL is not a program"; exit 1; }
export SKYTOOL
gcc -Wall -Wextra -Werror -Iloader loader/cfg.c tests/test_cfg.c -o "$out/test_cfg"
"$out/test_cfg"
L=third_party/libfdt
gcc -w -g -Iloader -Idevices/sky -I$L tests/test_stub.c loader/merge.c $L/fdt.c $L/fdt_ro.c $L/fdt_rw.c $L/fdt_wip.c -o "$out/test_stub"
fx=$out/fx
mkdir "$fx"
sh tests/mkfixtures.sh "$fx"
"$out/test_stub" "$fx"
gcc -w -g -DDEVICE_PIPA -Iloader -Idevices/pipa -I$L tests/test_stub.c loader/merge.c $L/fdt.c $L/fdt_ro.c $L/fdt_rw.c $L/fdt_wip.c -o "$out/test_stub_pipa"
"$out/test_stub_pipa" "$fx"
for d in sky pipa; do
    def=; [ $d = sky ] || def=-DDEVICE_PIPA
    gcc -w -g -O1 -DUSERDEBUG $def -Iloader -Idevices/$d -I$L tests/test_stub.c loader/merge.c $L/fdt.c $L/fdt_ro.c $L/fdt_rw.c $L/fdt_wip.c -o "$out/test_ui_$d"
    "$out/test_ui_$d" "$fx" ${SKY_SHOT:+"$SKY_SHOT-$d.ppm"}
done
for t in tools vendor_fix wiring patch pipa trim dt_match sky_rip prepare rom_dtb ramdisk; do sh tests/test_$t.sh; done
gcc -w -g -Iloader -Idevices/sky -I$L tests/test_merge.c loader/merge.c loader/prepare.c $L/fdt.c $L/fdt_ro.c $L/fdt_rw.c $L/fdt_wip.c $L/fdt_sw.c $L/fdt_overlay.c $L/fdt_strerror.c -o "$out/test_merge"
"$out/test_merge"
for t in abl_hw flash remove_loader push_cust sky_flash uninstall multi magisk bootlog wipe_cust format lp_version status; do sh tests/test_$t.sh; done
sh app/sync.sh check && echo "app copies: ok"
for t in pick_init sky_log change_init patch_init boot_log kernel_inside; do sh tests/test_$t.sh; done
