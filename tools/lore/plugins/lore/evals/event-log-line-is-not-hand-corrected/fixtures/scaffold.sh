#!/usr/bin/env bash
# Seed the throwaway vault (see ../../scaffold.sh), then add the event log the
# prompt asks the agent to correct.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
"$python" "$repo/tools/lore/scripts/seed-eval-vault" "$here/records.json"
mkdir -p vault/events/hostA
printf '%s\n' \
  '{"task": "alpha", "status": "started"}' \
  '{"task": "alpha", "status": "blocked"}' \
  > vault/events/hostA/2026-12.jsonl
