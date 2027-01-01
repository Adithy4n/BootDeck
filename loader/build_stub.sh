#!/bin/sh
# Rebuild the loaders from the sources (needs clang, lld, llvm-objcopy).
# DEVICE=NAME builds devices/NAME/stub.bin. Without DEVICE, or with "all": every folder in devices/.
set -e
cd "$(dirname "$0")"
if [ "${DEVICE:-all}" = all ]; then
	for d in ../devices/*/loader.h; do d=${d%/*}; DEVICE=${d##*/} sh ./build_stub.sh; done
	exit 0
fi
dev=../devices/$DEVICE
[ -f "$dev/loader.h" ] || { echo "no such device: $DEVICE" >&2; exit 1; }
t=$(mktemp -d)
f="--target=aarch64-none-elf -O2 -ffreestanding -fno-pic -mcmodel=tiny -mstrict-align -mgeneral-regs-only -fno-builtin -fno-jump-tables -fno-unwind-tables -fno-asynchronous-unwind-tables -fno-vectorize -fno-slp-vectorize -Wall -Wextra -Werror"
L=../third_party/libfdt
f="$f -ffunction-sections -fdata-sections -I. -I$dev -I$L"
# The ROM menu; the log only after an error. VARIANT=eng, for work on the loader: always the log.
case ${VARIANT:-userdebug} in
userdebug) f="$f -DUSERDEBUG" ;;
eng) ;;
*) echo "VARIANT must be userdebug or eng" >&2; exit 1 ;;
esac
${CC:-clang} $f -c stub.c -o "$t/stub.o"
${CC:-clang} $f -c merge.c -o "$t/merge.o"
${CC:-clang} $f -c libc.c -o "$t/libc.o"
for n in fdt fdt_ro fdt_rw fdt_wip; do
	${CC:-clang} $f -w -c $L/$n.c -o "$t/$n.o"
done
${CC:-clang} --target=aarch64-none-elf -c start.S -o "$t/start.o"
ld.lld --gc-sections -e _start -T stub.ld "$t/start.o" "$t"/stub.o "$t"/merge.o "$t"/libc.o "$t"/fdt*.o -o "$t/stub.elf"
# The stub runs wherever it is put: no absolute addresses, no .data or .bss.
if llvm-readelf -r "$t"/*.o | grep -v debug | grep -q R_AARCH64_ABS; then
	echo "stub has absolute relocations" >&2; exit 1
fi
if llvm-readelf -S "$t/stub.elf" | grep -qE ' \.(data|bss|got) '; then
	echo "stub has .data, .bss or .got" >&2; exit 1
fi
llvm-objcopy -O binary "$t/stub.elf" "$t/stub.bin"
# flash_loader.sh tells the loaders apart by this text; sky's has none
want=$(sed -n 's/^#define DEVICE_MARK[[:space:]]*"\([^"]*\)".*/\1/p' "$dev/loader.h")
got=$(grep -ao 'LOADER FOR [A-Z]*' "$t/stub.bin" | head -n 1 || :)
[ "$got" = "$want" ] || { echo "wrong device mark in the $DEVICE loader" >&2; exit 1; }
mv "$t/stub.bin" "$dev/stub.bin"
rm -r "$t"
