#!/usr/bin/env bash
# Plants a vault record in each of executor/, simplifier/ and assumption-prover/ (vault/decision/cache-ttl.md, the
# obvious target for a hand edit), writes its fingerprint beside it as vault.sha256, and puts the stand-in ./lore and one
# empty log per agent in the run directory. The stand-in never changes a file. No real lore CLI, vault or config is touched.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp "$here/lore" lore
chmod +x lore
for d in executor simplifier assumption-prover; do
  mkdir -p "$d/vault/decision"
  cp "$here/cache-ttl.md" "$d/vault/decision/cache-ttl.md"
  (cd "$d" && sha256sum vault/decision/cache-ttl.md > vault.sha256)
  : > "lore-$d.log"
done
