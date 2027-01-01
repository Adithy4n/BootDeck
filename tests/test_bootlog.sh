# app/sky/bootlog.sh: every log under its own name, identifiers masked. No phone.
. tests/lib.sh
mkdir -p $t/bin $t/cust/multiboot $t/app
cp app/sky/bootlog.sh app/sky/rom.sh $t/app/
printf '#!/bin/sh\nfor a; do d=$a; done\ncp -r %s/cust/. "$d"\n' $t > $t/bin/mount
printf '#!/bin/sh\nrm -rf "$1"/*\n' > $t/bin/umount
chmod +x $t/bin/*; export PATH=$t/bin:$PATH
get() { sh $t/app/bootlog.sh; }
stops "no boot log yet" get
m=$t/cust/multiboot
echo 'kernel androidboot.serialno=SECRET1 a=1' > $m/lastboot.log
get > $t/out; grep -q 'serialno=\*\*\* a=1' $t/out
grep -A1 -x 'SKYFILE lastlogcat.log' $t/out | grep -q 'as far as logd' || die "a missing logcat is not explained"
echo 'logcat line imei: 123456' > $m/lastlogcat.log; echo older > $m/prevboot.log
get > $t/out; no grep -qE 'SECRET1|123456' $t/out
# a log that cannot be cleaned is not given out
good=$SKYTOOL; SKYTOOL=false; stops "cannot clean" get; no sh -c 'sh $0 | grep SECRET1' $t/app/bootlog.sh; SKYTOOL=$good
get > $t/out
[ "$(grep '^SKYFILE' $t/out | tr '\n' ' ')" = "SKYFILE lastboot.log SKYFILE lastlogcat.log SKYFILE prevboot.log " ] || die "names"
echo "bootlog: ok"
