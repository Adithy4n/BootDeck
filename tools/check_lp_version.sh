#!/bin/sh
# usage: check_lp_version.sh TOOLS_TAG INIT_TAG...
# imgtool, lpmake and lpunpack are built from TOOLS_TAG. They write the partition tables that the
# init of INIT_TAG reads. Fails if the table format differs. Downloads one header per tag.
AOSP=${AOSP:-https://android.googlesource.com}
[ $# -ge 2 ] || { echo "usage: $0 TOOLS_TAG INIT_TAG..."; exit 2; }
TMP=$(mktemp -d) || exit 2
trap 'rm -rf "$TMP"' EXIT

fail() { echo "::error::$*"; exit 1; }

# format TAG: print the format constants, one "NAME VALUE" per line
format() {
  # Android 16 and older keep fs_mgr in system/core, 17 has its own project
  for spec in platform/system/core:fs_mgr/ platform/system/fs/fs_mgr:; do
    dir="$TMP/$1-$(basename "${spec%%:*}")"
    rm -rf "$dir" "$dir.fmt"   # the same tag may be checked twice
    git clone -q --depth 1 --branch "$1" --filter=blob:none --no-checkout \
      "$AOSP/${spec%%:*}" "$dir" 2>/dev/null || continue
    git -C "$dir" show "HEAD:${spec##*:}liblp/include/liblp/metadata_format.h" 2>/dev/null |
      awk '$1 == "#define" && $2 ~ /^LP_(METADATA_(GEOMETRY_MAGIC|HEADER_MAGIC|MAJOR_VERSION|MINOR_VERSION_MIN|MINOR_VERSION_MAX)|SECTOR_SIZE)$/ {print $2, $3}' |
      sort > "$dir.fmt"
    # all six or nothing: a renamed or moved constant must not pass the comparison
    [ "$(wc -l < "$dir.fmt")" -eq 6 ] && { cat "$dir.fmt"; return 0; }
  done
  return 1
}

tools=$1; shift
want=$(format "$tools") || fail "cannot read the partition format of $tools"
for tag in "$@"; do
  got=$(format "$tag") || fail "cannot read the partition format of $tag (tag missing, or the header moved)"
  if [ "$got" != "$want" ]; then
    echo "--- $tools (tools)"; echo "$want"
    echo "--- $tag (init)"; echo "$got"
    fail "partition format changed in $tag. The $tools tools are not enough: update them before building."
  fi
  echo "OK: $tag uses the same partition format as $tools"
done
