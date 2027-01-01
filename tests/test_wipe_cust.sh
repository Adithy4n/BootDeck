# wipe_cust.sh with fake getprop, mount and umount. No phone.
here=$(pwd)
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
mkdir -p $t/bin
printf '#!/bin/sh\ncase $1 in ro.product.device) echo ${DEV-sky} ;; ro.boot.sky_loader) echo $BOOTED ;; esac\n' > $t/bin/getprop
printf '#!/bin/sh\nexit ${MOUNT_RC:-0}\n' > $t/bin/mount
printf '#!/bin/sh\nexit 0\n' > $t/bin/umount
chmod 755 $t/bin/*
fill() { mkdir -p $t/c/multiboot $t/c/app $t/c/lost+found; touch $t/c/multiboot/boot.cfg $t/c/app/x $t/c/.hidden; }
run() { PATH="$t/bin:$PATH" SKY_CUST=$t/c sh "$here/tools/wipe_cust.sh" "$@" >$t/log 2>&1; }
bad() { echo "test_wipe_cust: $1"; cat $t/log; exit 1; }
fill
run && bad "ran without WIPE"
DEV=other run WIPE && bad "ran on another phone"
BOOTED=rom run WIPE && bad "ran in the test boot"
MOUNT_RC=1 run WIPE && bad "ran without cust mounted"
[ -f $t/c/app/x ] || bad "deleted after a refusal"
run WIPE || bad "failed"
[ "$(ls -A $t/c)" = lost+found ] || bad "files left"
echo "wipe cust: ok"
