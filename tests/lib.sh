# Shared by the tests. Run from the repo root with SKYTOOL set (tests/run.sh does this).
set -e
[ -n "${SKYTOOL:-}" ] || { echo "set SKYTOOL, or run: sh tests/run.sh"; exit 1; }
export SKYTOOL
root=$(pwd)
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
# fx DIR: unpack that folder of the fixtures into $t
fx() { tar xzf "$root/tests/fixtures.tar.gz" -C "$t" "$1"; }
die() { echo "FAIL: $*"; exit 1; }
# no CMD: CMD must fail
no() { if "$@" >/dev/null 2>&1; then die "should have failed: $*"; fi; }
# stops TEXT CMD: CMD must fail and say TEXT
stops() {
    want=$1; shift
    if out=$("$@" 2>&1); then die "accepted: $*"; fi
    case $out in *"$want"*) ;; *) die "$* said: $out (wanted: $want)" ;; esac
}
same() { cmp "$1" "$2" || die "$1 differs from $2"; }
