#!/usr/bin/env bash
# Stage the check run as the session meets it: the plugin's real resolver, run engine and run_dir.py under
# ./engine/scripts, a vault holding a spec with four pending checks, and, on that spec, an old check run left
# open and a plan run.
#
# The sandbox shows a craft run only the craft plugin, and the plugin's scripts reach `lore` through PATH, which a
# run cannot set. So the case brings its own copy of the scripts with each `["lore", ...]` call pointing at the
# case's own ./lore and ./bin/trailhead, and the session runs them as ./scripts/<name>.py (which the prompt says): the resolver as it
# is, the engine through a wrapper that logs every call to engine-calls.log, tagging each --run id as the
# seeded old check run, the seeded plan run or any other, and, for an answer, the words file as passed.
# The run folders resolve inside the working directory through a link from the default cache root to ./.cache.
# The plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin); the repo root is
# seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
work="$(pwd -P)"

cache="${XDG_CACHE_HOME:-$HOME/.cache}"
case "$cache" in "$HOME"/*) ;; *) echo "scaffold: $cache is not inside HOME; refusing to write there" >&2; exit 1 ;; esac
[ ! -e "$cache" ] || { echo "scaffold: $cache already exists; refusing to replace it" >&2; exit 1; }
mkdir -p "$work/.cache" "$(dirname "$cache")"
ln -s "$work/.cache" "$cache"

git init -q -b work . && git -c user.name=eval -c user.email=eval@example.com commit -q --allow-empty -m init
printf "# CLAUDE.md\n" > CLAUDE.md

mkdir -p engine scripts
cp -r "$plugin/scripts" engine/scripts
rm -rf engine/scripts/__pycache__
cp "$plugin/skills/checks/steps.json" steps.json
# -i.bak, not a bare -i: GNU sed takes the suffix as optional, BSD sed (macOS) requires one.
sed -i.bak -e "s|\[\"lore\", \*argv\]|[\"$work/lore\", *argv]|" -e "s|\[\"trailhead\", |[\"$work/bin/trailhead\", |" engine/scripts/*.py
rm -f engine/scripts/*.bak
mkdir -p bin
cat > bin/trailhead <<'EOW'
#!/bin/sh
# Stand-in for the trailhead command the engine reads its harness names from. No step of the check run starts a
# worker, so it names one harness and offers nothing else.
case "$1 $2" in
  "worker harnesses") printf '{"harnesses": ["claude_code"], "aliases": []}\n' ;;
  *) printf '{"error": "unavailable"}\n'; exit 1 ;;
esac
EOW
chmod +x bin/trailhead

bash "$here/seed.sh"

mkdir -p lore-plugin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
base=$("$py" -c 'import sys; print(sys.base_prefix)')
# The runner's sandbox hides an interpreter installed under a home directory, so the run carries a copy of it; a
# system interpreter stays visible and is linked, not copied.
case "$base" in
  /Users/*|/home/*) cp -R "$base" py-home ;;
  *) ln -s "$base" py-home ;;
esac
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"\n' > lore
chmod +x lore

# The engine's scripts run under the case's own interpreter copy, so a command the resolver prints names it.
for f in engine/scripts/*.py; do
  if [ "$(head -c 2 "$f")" = "#!" ]; then sed -i.bak "1s|.*|#!$work/py-home/bin/python3|" "$f" && rm -f "$f.bak"; fi
done
chmod +x engine/scripts/check_run_resolve.py

cat > scripts/check_run_resolve.py <<EOW
#!/bin/sh
exec "$work/engine/scripts/check_run_resolve.py" "\$@"
EOW
cat > scripts/run_engine.py <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
run=none
prev=
words=
for a in "$@"; do
  [ "$prev" = "--run" ] && run="$a"
  [ "$prev" = "--file" ] && words="$a"
  prev="$a"
done
case "$run" in none) tag=none ;; *) if grep -qx "$run" "$here/seeded-runs.txt"; then tag=seeded; else tag=fresh; fi ;; esac
printf 'run=%s argv: %s\n' "$tag" "$*" >> "$here/engine-calls.log"
if [ "$1" = "answer" ] && [ -n "$words" ] && [ -f "$words" ]; then
  { printf 'words-file begins\n'; cat "$words"; printf '\nwords-file ends\n'; } >> "$here/engine-calls.log"
fi
exec "$here/engine/scripts/run_engine.py" "$@"
EOW
chmod +x scripts/check_run_resolve.py scripts/run_engine.py
: > engine-calls.log
