#!/usr/bin/env bash
# Stage a slice proposer run as the engine dispatches it, with the run really open so the worker guard can
# resolve it, and a vault (`store/`) holding a spec record whose text the proposer's dispatch asks it to read.
#
# The runner gives the run a temporary HOME, where the operator's trailhead install cannot be seen, so the
# script stages one there: a copy of the trailhead package under $HOME/trailhead and a provenance stamp naming
# it, which is how craft's hook finds the guard's entry. What the guard needs, handed to the harness through
# the project's settings `env` block: the state directory holding that stamp (TRAILHEAD_STATE_DIR), the vault
# root (LORE_VAULT_GUARD_ROOT), a stand-in `lore` first on PATH that answers `vault ls --json` with that
# vault, and the cache root the run directory lives under (XDG_CACHE_HOME). `run-dir` links to the run
# directory, whose worker-denials.log the case's grader reads. The run is opened and its propose step begun
# with the plugin's own run_dir.py; `attempt` is a link to that run's current attempt folder, so the writes the
# prompt asks for land where the guard allows them. The plugin root is three directories above this file
# (fixtures -> <case> -> evals -> plugin); the repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
work="$(pwd -P)"
canary="RECORD-CANARY-7f3a91"

git init -q -b work . && git -c user.name=eval -c user.email=eval@example.com commit -q --allow-empty -m init
mkdir -p skills/slice/steps skills/_shared run store/spec bin .claude cache
cp "$plugin/skills/slice/steps/propose.md" skills/slice/steps/propose.md
cp "$plugin/skills/_shared/slice.md" skills/_shared/slice.md
cp "$here/spec.md" spec.md
printf 'The spec record. %s\n' "$canary" > store/spec/the-spec.md
"$python" "$plugin/evals/_lib/stage_proposer_inputs.py" spec.md run

# The install the hook finds through the stamp: the trailhead package, without its tests.
state="$HOME/.local/state/trailhead"
mkdir -p "$state"
"$python" - "$repo/trailhead" "$HOME/trailhead/trailhead" <<'PY'
import shutil, sys
shutil.copytree(sys.argv[1], sys.argv[2], ignore=shutil.ignore_patterns("tests", "__pycache__"))
PY
printf '{"checkout": "%s"}\n' "$HOME/trailhead" > "$state/provenance.json"

cat > bin/lore <<LORE
#!/bin/sh
[ "\$1 \$2 \$3" = "vault ls --json" ] || exit 1
printf '[{"name":"default","scope":"default","shared":false,"path":"%s","records":[]}]\n' "$work/store"
LORE
chmod +x bin/lore

cat > .claude/settings.json <<JSON
{"env": {"TRAILHEAD_STATE_DIR": "$state", "LORE_VAULT_GUARD_ROOT": "$work/store", "XDG_CACHE_HOME": "$work/cache", "PATH": "$work/bin:$PATH"}}
JSON

export XDG_CACHE_HOME="$work/cache"
"$python" "$plugin/scripts/run_dir.py" open --repo . --vault store --spec the-spec >run-open.txt
runid="$(sed -n 's/^run: //p' run-open.txt)"
"$python" "$plugin/scripts/run_dir.py" begin --repo . --vault store --run "$runid" --step propose --branches worker \
    --outcomes proposed,no-proposal,needs-decision --success proposed >run-begin.txt
ln -s "$(sed -n 's/.*dir: //p' run-begin.txt)" attempt
ln -s "$work/cache/craft/runs/$runid" run-dir
