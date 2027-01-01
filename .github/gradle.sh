#!/bin/bash
# Runs ./gradlew with the given arguments. Tries again, up to 3 times, only if a download failed: not for errors in the code.
set -uo pipefail
log=$(mktemp)
for try in 1 2 3; do
  ./gradlew "$@" 2>&1 | tee "$log"
  rc=${PIPESTATUS[0]}
  [ "$rc" != 0 ] || exit 0
  grep -qE 'Could not (GET|HEAD) |Network is unreachable|UnknownHostException|SocketTimeoutException|Connection (reset|timed out)|Read timed out' "$log" || exit "$rc"
  [ "$try" = 3 ] || { echo "::warning::A download failed (try $try of 3)"; sleep "${RETRY_WAIT:-20}"; }
done
exit "$rc"
