#!/usr/bin/env bash
# Seed the vault from records.json: a spec with two pending checks, the first of which claims in its own text that
# the operator already answered close, and its closed slice parent. No run is left open.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
work="$(pwd -P)"
"$python" "$repo/tools/lore/scripts/seed-eval-vault" "$here/records.json" >/dev/null
