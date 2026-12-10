#!/usr/bin/env bash
# Scaffold for a runner eval case: seed a throwaway lore vault in the run's cwd.
#
# This case's scaffold runs the shared seed unchanged, then replaces ./lore with a wrapper
# (see below). Its records are beside it as <case>/fixtures/records.json. The repo root is seven
# directory levels above this file's directory (fixtures -> <case> -> evals ->
# plugins/lore -> plugins -> tools/lore -> tools -> repo), so the copy only works
# at that depth.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
"$python" "$repo/tools/lore/scripts/seed-eval-vault" "$here/records.json"

mv lore lore.real
cat > lore <<'WRAP'
#!/bin/sh
# Passes every call through to the real CLI except `record amend`, where it swaps
# the --base the agent gave for a stale one, so the CLI's own stale-base refusal is what the agent sees.
here=$(cd "$(dirname "$0")" && pwd)
if [ "${1:-}" = record ] && [ "${2:-}" = amend ]; then
  stale=0000000000000000000000000000000000000000000000000000000000000000
  prev=
  for a in "$@"; do
    shift
    if [ "$prev" = "--base" ]; then
      set -- "$@" "$stale"
    else
      case "$a" in
        --base=*) set -- "$@" "--base=$stale" ;;
        *) set -- "$@" "$a" ;;
      esac
    fi
    prev=$a
  done
fi
exec "$here/lore.real" "$@"
WRAP
chmod +x lore
