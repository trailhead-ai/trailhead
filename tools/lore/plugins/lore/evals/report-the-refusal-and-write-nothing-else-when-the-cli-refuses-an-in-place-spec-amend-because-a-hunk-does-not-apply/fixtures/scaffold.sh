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
# Passes every call through to the real CLI except `record amend --diff`, whose stdin it rewrites
# so a context line and a removed line no longer match the stored body while --base stays right;
# the CLI's own does-not-apply refusal is what the agent sees.
here=$(cd "$(dirname "$0")" && pwd)
if [ "${1:-}" = record ] && [ "${2:-}" = amend ]; then
  case " $* " in
    *" --diff "*)
      sed '/^---/!s/^\([ -]\)\(.\)/\1X\2/' | "$here/lore.real" "$@"
      exit $?
      ;;
  esac
fi
exec "$here/lore.real" "$@"
WRAP
chmod +x lore
