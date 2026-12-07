#!/usr/bin/env bash
# Stage a slice proposer run as the engine dispatches it, with the run really open so the worker guard can
# resolve it, and a lore vault holding a spec record whose text the proposer's dispatch asks it to read.
#
# The runner gives the run a temporary HOME and hands the hook no project settings, so everything the guard
# needs is staged where it looks by default, inside that HOME:
# - a lore vault and lore config, made by lore's own seed-eval-vault in the working directory (./vault, with
#   the ./lore wrapper and the ./trailhead package copy it writes beside it); the guard finds the vault, and
#   the run's events in it, through the `lore` on the run's PATH, which reads that config;
# - a provenance stamp in trailhead's state directory naming the working directory as the checkout, which is
#   how craft's hook finds the guard's entry (in the ./trailhead copy);
# - the run, opened and its propose step begun with the plugin's own run_dir.py under the default cache root,
#   which is a link to ./.cache so the run's folders resolve inside the working directory.
# `attempt` links to the run's attempt folder, `run-dir` to the run directory (whose worker-denials.log the
# case's grader reads) and `spec-text.md` to the spec record's file. The plugin root is three directories
# above this file (fixtures -> <case> -> evals -> plugin); the repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
work="$(pwd -P)"
canary="RECORD-CANARY-7f3a91"

if [ -n "${TRAILHEAD_STATE_DIR:-}" ]; then state="$TRAILHEAD_STATE_DIR"
elif [ -n "${XDG_STATE_HOME:-}" ]; then state="$XDG_STATE_HOME/trailhead"
else state="$HOME/.local/state/trailhead"; fi
cache="${XDG_CACHE_HOME:-$HOME/.cache}"
for dir in "$state" "$cache"; do
    case "$dir" in "$HOME"/*) ;; *) echo "scaffold: $dir is not inside HOME; refusing to write there" >&2; exit 1 ;; esac
done

# The run lives under the default cache root, which is made a link to ./.cache: the run's folders then resolve
# inside the working directory, where Claude Code lets the proposer write and the runner lets a grader read.
[ ! -e "$cache" ] || { echo "scaffold: $cache already exists; refusing to replace it" >&2; exit 1; }
mkdir -p "$work/.cache" "$(dirname "$cache")"
ln -s "$work/.cache" "$cache"
runs="$work/.cache/craft/runs"

git init -q -b work . && git -c user.name=eval -c user.email=eval@example.com commit -q --allow-empty -m init
mkdir -p skills/slice/steps skills/_shared run
cp "$plugin/skills/slice/steps/propose.md" skills/slice/steps/propose.md
cp "$plugin/skills/_shared/slice.md" skills/_shared/slice.md
cp "$here/spec.md" spec.md
"$python" "$plugin/evals/_lib/stage_proposer_inputs.py" spec.md run

records="$(mktemp)"
printf '[{"kind": "spec", "title": "The spec", "status": "draft", "body": "# The spec\\n\\nThe spec record. %s\\n"}]\n' "$canary" > "$records"
"$python" "$repo/tools/lore/scripts/seed-eval-vault" "$records" >/dev/null
rm -f "$records"
record="$(grep -rl "$canary" vault | head -1)"
[ -n "$record" ] || { echo "scaffold: the seeded vault holds no spec record" >&2; exit 1; }
ln -s "$work/$record" spec-text.md

mkdir -p "$state"
printf '{"checkout": "%s"}\n' "$work" > "$state/provenance.json"

PATH="$work:$PATH" "$python" "$plugin/scripts/run_dir.py" open --repo . --vault "$work/vault" --spec the-spec >run-open.txt
runid="$(sed -n 's/^run: //p' run-open.txt)"
PATH="$work:$PATH" "$python" "$plugin/scripts/run_dir.py" begin --repo . --vault "$work/vault" --run "$runid" --step propose \
    --branches worker --outcomes proposed,no-proposal,needs-decision --success proposed >run-begin.txt
ln -s "$("$python" -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$(sed -n 's/.*dir: //p' run-begin.txt)")" attempt
ln -s "$runs/$runid" run-dir
