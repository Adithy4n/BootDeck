#!/system/bin/sh
# One script for PC (adb), recovery and rooted Android.
#   PC:      bash imgtool.sh [command]     (keep the imgtool binary beside it)
#   Device:  sh /data/local/tmp/imgtool.sh [command]
# Commands:
#   test (default)     run, reboot, run again: 64 MB write then verify
#   check              environment checks only
#   write NAME FILE    FILE = full path on the device
#   verify NAME FILE
#   delete NAME        booted Android only
#   clean              remove the test image (booted Android only)
D=/data/local/tmp
LOG=$D/imgtool.log
die() { echo "STOP: $*"; exit 1; }

CMD=${1:-test}
case "$CMD" in
    test|check|clean) ;;
    delete) [ -n "$2" ] || die "usage: delete NAME" ;;
    write|verify) [ -n "$3" ] || die "usage: $CMD NAME FILE" ;;
    *) die "commands: test check write verify delete clean" ;;
esac
case "$2$3" in *[!A-Za-z0-9._/-]*) die "no spaces or special characters in NAME/FILE" ;; esac

# ---------- 1. on the PC: push and run over adb ----------
if ! command -v getprop >/dev/null 2>&1; then
    export MSYS_NO_PATHCONV=1
    command -v adb >/dev/null || die "adb not found"
    cd "$(dirname "$0")" || exit 1
    [ -f imgtool ] || die "put the imgtool binary next to this script"
    adb get-state >/dev/null 2>&1 || adb devices | grep -q recovery || die "no device"
    adb push imgtool $D/imgtool || die "push failed (is /data decrypted?)"
    adb push "$(basename "$0")" $D/imgtool.sh || die "push failed"
    exec adb shell "sh $D/imgtool.sh $*"
fi

# ---------- 2/3. on the device: get root ----------
if [ "$(id -u)" != 0 ]; then
    exec su -c "sh $D/imgtool.sh $*"
    die "su failed"
fi

MODE=android
if [ "$(getprop ro.bootmode)" = recovery ] || [ -e /sbin/recovery ] || [ -e /system/bin/recovery ]; then
    MODE=recovery
    grep -q " /metadata " /proc/mounts || mount /metadata 2>/dev/null
fi
echo "Mode: $MODE"

case "$MODE:$CMD" in
    recovery:delete|recovery:clean) die "delete from booted Android, not recovery" ;;
esac

grep -q " /metadata " /proc/mounts || die "/metadata is not mounted"
DEV=$(awk '$2=="/data"{print $1; exit}' /proc/mounts)
[ -n "$DEV" ] || die "/data is not mounted. Decrypt it first. Do NOT format."
case "$(readlink -f "$DEV")" in
    */dm-*) ;;
    *) die "/data is on $DEV, not device-mapper" ;;
esac
[ -d /data/media/0 ] || die "/data looks undecrypted"

cd $D || die "$D missing"
[ -f imgtool ] || die "$D/imgtool not found"
chmod 755 imgtool
./imgtool >>$LOG 2>&1
[ $? = 2 ] || { tail -5 $LOG; die "imgtool can't start in this environment"; }
[ "$CMD" = check ] && { echo "CHECK OK"; exit 0; }

run() {
    mkdir -p /data/gsi/test/rom /metadata/gsi/test/rom || die "cannot create folders"
    echo "+ imgtool $*"
    ./imgtool "$@" >>$LOG 2>&1
    rc=$?
    sync
    tail -5 $LOG
    [ $rc = 0 ] && return 0
    { dmesg | grep -iE "avc|dm-|device-mapper|f2fs" | tail -40; } >>$LOG 2>&1
    die "$1 failed. Don't retry blindly. Log: $LOG"
}

case "$CMD" in
    write|verify) run "$CMD" "$2" "$3"; echo "$CMD OK" ;;
    delete) run delete "$2"; echo "Deleted $2" ;;
    clean) run delete test64; rm -f t.bin t.bootid; echo "Test image removed" ;;
    test)
        BOOT=$(cat /proc/sys/kernel/random/boot_id)
        if [ ! -f t.bootid ]; then
            head -c 67108864 /dev/urandom >t.bin || die "cannot create t.bin"
            run write test64 $D/t.bin
            echo "$BOOT" >t.bootid
            sync
            echo "WRITE OK. Reboot (Android or recovery), then run again."
        else
            [ "$(cat t.bootid)" != "$BOOT" ] || die "reboot first"
            run verify test64 $D/t.bin
            echo "PASS. In Android, remove it with: clean"
        fi ;;
esac
