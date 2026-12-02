#!/usr/bin/env bash
# local_enc.sh - the enc.yml encryption step, run outside GitHub Actions.
# Same key derivation, same OAEP wrap, same verify-before-delete, so the output is
# indistinguishable from what a runner produces.
#
# usage: local_enc.sh <id> <dir-with-mp4s> [outdir]
#   writes <name>.flk next to each <name>.mp4 (in outdir when given) and <id>.key
#   refuses to delete a plain file unless its .flk decrypts back to the exact same bytes.
set -euo pipefail

ID="${1:?id}"
SRC="${2:?dir with the mp4 files}"
OUT="${3:-$SRC}"
PUB="${FLK_PUB:-$(cd "$(dirname "$0")/.." && pwd)/flk-pub.pem}"

printf '%s' "$ID" | grep -Eq '^[a-z0-9]+$' || { echo "bad id"; exit 1; }
[ -s "$PUB" ] || { echo "missing public key $PUB"; exit 1; }
mkdir -p "$OUT"

shopt -s nullglob
files=("$SRC"/*.mp4)
[ "${#files[@]}" -gt 0 ] || { echo "no plain files to encrypt"; exit 0; }

# one random 32-byte key for the whole work, per-file subkeys derived from the name
K="$(openssl rand -hex 32)"
hm() { python3 -c 'import hmac,hashlib,sys; print(hmac.new(bytes.fromhex(sys.argv[1]), sys.argv[2].encode(), hashlib.sha256).hexdigest())' "$K" "$1"; }

for f in "${files[@]}"; do
  b="$(basename "$f" .mp4)"
  fk="$(hm "k|$b")"
  iv="$(hm "i|$b" | cut -c1-32)"
  openssl enc -aes-256-ctr -K "$fk" -iv "$iv" -in "$f" -out "$OUT/$b.flk"
  openssl enc -d -aes-256-ctr -K "$fk" -iv "$iv" -in "$OUT/$b.flk" | cmp -s - "$f" \
    || { echo "verify failed for $b - plain file kept"; rm -f "$OUT/$b.flk"; exit 1; }
  [ "$OUT/$b.flk" = "$f" ] || rm -f "$f"
  echo "encrypted $b ($(stat -c %s "$OUT/$b.flk") bytes)"
done

printf '%s' "$K" | python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read()))' \
  | openssl pkeyutl -encrypt -pubin -inkey "$PUB" \
      -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 -pkeyopt rsa_mgf1_md:sha256 \
  | base64 -w0 > "$OUT/$ID.key"

echo "wrote $OUT/$ID.key ($(stat -c %s "$OUT/$ID.key") bytes)"
