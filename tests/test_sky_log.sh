#!/bin/sh
# Host test of ramdisk/sky_log.h with a plain file as the kernel log. Mounting cust is not tested.
set -e
d=$(mktemp -d)
mkdir -p "$d/stub/android-base" "$d/cust"
cat > "$d/stub/android-base/logging.h" <<'H'
#pragma once
#include <iostream>
#define PLOG(x) std::cerr
#define LOG(x) std::cerr
H
cat > "$d/t.cpp" <<H
#define SKY_LOG_KMSG "$d/kmsg"
#define SKY_LOG_DIR "$d/cust"
#define SKY_LOG_ROUNDS 2
#define SKY_LOG_SECONDS 2
#define SKY_LOG_NS "$d/ns"
#define SKY_LOG_LOGCAT "$d/logcat"
#define SKY_LOG_SETNS(fd) 0   /* no root here */
#define SKY_LOG_SYS "$d/sys"
#define SKY_LOG_CMDLINE "$d/cmdline"
#define SKY_LOG_BOOTCONFIG "$d/bootconfig"
#include "sky_log.h"
int main(int argc, char**) {
    if (argc == 1) { SkyLogRun(); return 0; }
    int a = 0, b = 0;
    if (!SkyFindCust(&a, &b)) return 1;
    printf("%d:%d\\n", a, b);
}
H
g++ -Wall -Wextra -Werror -Wno-unused-function -D_GNU_SOURCE -I"$d/stub" -Iramdisk "$d/t.cpp" -o "$d/t"
log=$d/cust/multiboot/lastboot.log
"$d/t"; [ ! -e "$log" ]    # no kernel log: writes nothing
printf '6,1,1,-;first boot\n' > "$d/kmsg"
"$d/t"; grep -q 'first boot' "$log"
grep -q '(not read)' "$log"    # no /proc files: said, and the kernel log still follows
printf 'console=ttyMSM0 androidboot.serialno=SECRET1 wifimacaddr="SE CRET2" rom.only=1\n' > "$d/cmdline"
printf 'androidboot.hardware = "qcom"\nandroidboot.serialno = "SECRET3"\nandroidboot.cpuid=SECRET4\n' > "$d/bootconfig"
"$d/t"; grep -q 'rom.only=1' "$log"; grep -q 'hardware = "qcom"' "$log"; grep -q 'first boot' "$log"
grep -q 'serialno=\*\*\* wifimacaddr="\*\*\*"' "$log"
! grep -q SECRET "$log"
printf '6,1,1,-;second boot\n' > "$d/kmsg"
"$d/t"; grep -q 'second boot' "$log"; grep -q 'first boot' "$d/cust/multiboot/prevboot.log"
rm "$d/cmdline" "$d/bootconfig"    # the cap is for the kernel log
head -c 12000000 /dev/zero > "$d/kmsg"
"$d/t"; [ "$(wc -c < "$log")" -le 10485900 ]    # size cap
lc=$d/cust/multiboot/lastlogcat.log
[ -f "$lc" ] && [ ! -s "$lc" ]    # no logcat yet: tried again, no output, no harm
: > "$d/ns"; printf '6,1,1,-;x\n' > "$d/kmsg"
printf '#!/bin/sh\necho "run $*"\n' > "$d/logcat"; chmod +x "$d/logcat"
"$d/t"; ! grep -q ' -T 1' "$lc"    # only errors so far: it must still ask for everything
printf '#!/bin/sh\necho "run $*"\necho "--------- beginning of main"\n' > "$d/logcat"
"$d/t"; head -n 1 "$lc" | grep -qx 'run -b main,system,crash -v threadtime'
sed -n 3p "$lc" | grep -q 'threadtime -T 1'    # it ended: started again, only new lines
printf '#!/bin/sh\nexec /bin/cat /dev/zero\n' > "$d/logcat"
"$d/t"; n=$(wc -c < "$lc"); [ $n -le 10485760 ] && [ $n -gt 10000000 ]    # its own 10 MB
[ -s "$d/cust/multiboot/prevlogcat.log" ]
! pgrep -f "$d/logcat" >/dev/null    # nothing left running
mkdir -p "$d/sys/sda1" "$d/sys/sda2"
printf 'MAJOR=8\nMINOR=1\nPARTNAME=custom\n' > "$d/sys/sda1/uevent"
! "$d/t" find    # no cust yet
printf 'MAJOR=259\nMINOR=7\nPARTNAME=cust\n' > "$d/sys/sda2/uevent"
[ "$("$d/t" find)" = 259:7 ]
rm -rf "$d"
echo "sky log: ok"
