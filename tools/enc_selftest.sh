#!/usr/bin/env bash
# enc_selftest.sh - re-runs the encryption proof: two files in, .flk + .key out,
# every .flk must decrypt back to the exact same bytes before the plain file goes.
set -euo pipefail
D="$(mktemp -d)"; head -c 3000000 /dev/urandom > "$D/vt-1080.mp4"; head -c 1500000 /dev/urandom > "$D/vt-720.mp4"
"$(dirname "$0")/local_enc.sh" vt "$D"
ls -l "$D"; echo "self-test ok: $(ls "$D"/*.flk | wc -l) encrypted, key $(stat -c %s "$D"/vt.key) bytes"
