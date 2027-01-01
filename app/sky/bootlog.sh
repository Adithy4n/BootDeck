# The boot logs of the Dualbooted ROM (Advanced > Boot logging), for the app: sh bootlog.sh. Reads cust only.
# Prints the logs of the last boot and the one before, identifiers masked. lastboot = kernel, lastlogcat = logd.
# A line "SKYFILE NAME" starts each one; the app makes a zip of them.
here=$(cd "$(dirname "$0")" && pwd)
. "$here/rom.sh"     # sets rom and romdir from SKY_ROM
c=$here/cust_log
mkdir -p "$c"
mount -o ro -t ext4 "${SKY_CUST_DEV:-/dev/block/by-name/cust}" "$c" || { echo "STOP: cannot read cust"; exit 2; }
trap 'umount "$c"; rmdir "$c" 2>/dev/null' EXIT
f=$c/multiboot/lastboot.log
[ -f "$f" ] || { echo "STOP: no boot log yet. Turn on Advanced > Boot logging, boot the Dualbooted ROM once, then try again. Flash ROM deletes the old logs, so boot the ROM again after it."; exit 1; }
for n in lastboot lastlogcat prevboot prevlogcat; do
    f=$c/multiboot/$n.log
    if [ ! -s "$f" ]; then
        [ $n != lastlogcat ] || printf 'SKYFILE %s.log\nempty: the boot did not get as far as logd\n' $n
        continue
    fi
    echo "SKYFILE $n.log"
    "${SKYTOOL:-skytool}" clean-log "$f" || { echo "STOP: cannot clean $n.log"; exit 1; }
done
