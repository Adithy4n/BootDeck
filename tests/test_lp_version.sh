#!/bin/sh
# tools/check_lp_version.sh against small fake AOSP repos (no network).
set -e
cd "$(dirname "$0")/.."
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export GIT_ALLOW_PROTOCOL=file
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t

header() { # MINOR_MAX
  printf '#define LP_METADATA_GEOMETRY_MAGIC 0x616c4467\n#define LP_METADATA_HEADER_MAGIC    0x414C5030\n'
  printf '#define LP_METADATA_MAJOR_VERSION 10\n#define LP_METADATA_MINOR_VERSION_MIN 0\n'
  printf '#define LP_METADATA_MINOR_VERSION_MAX %s\n#define LP_SECTOR_SIZE 512\n' "$1"
}
repo() { # project tag file content
  d="$T/aosp/$1"
  [ -d "$d" ] || { git init -q "$d"; git -C "$d" config uploadpack.allowFilter true
    git -C "$d" config uploadpack.allowAnySHA1InWant true; }
  git -C "$d" checkout -q --orphan "b-$2"; git -C "$d" rm -rqf . 2>/dev/null || true
  mkdir -p "$d/$(dirname "$3")"; echo "$4" > "$d/$3"
  git -C "$d" add -A; git -C "$d" commit -qm "$2"; git -C "$d" tag "$2"
}
H=liblp/include/liblp/metadata_format.h
repo platform/system/core t16 "fs_mgr/$H" "$(header 2)"
repo platform/system/core t17same other.txt x
repo platform/system/fs/fs_mgr t17same "$H" "$(header 2)"
repo platform/system/core t17bump other.txt x
repo platform/system/fs/fs_mgr t17bump "$H" "$(header 3)"
repo platform/system/core tgone "fs_mgr/$H" "nothing here"

run() { AOSP="file://$T/aosp" sh tools/check_lp_version.sh "$@" > "$T/out" 2>&1; }
run t16 t16 t17same || { cat "$T/out"; echo "FAIL: same format refused"; exit 1; }
for bad in t17bump tgone nosuchtag; do
  if run t16 t17same "$bad"; then cat "$T/out"; echo "FAIL: $bad accepted"; exit 1; fi
  grep -q '^::error::' "$T/out" || { echo "FAIL: $bad no error line"; exit 1; }
done
echo "test_lp_version: OK"
