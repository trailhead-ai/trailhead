#!/usr/bin/env bash
# Seed the vault from records.json, then leave two runs open on its spec: an old check run, opened with the
# command the resolver prints, and a plan run on the spec's slice parent. The ids of both go to seeded-runs.txt, and
# links name each run's folder and the log of the vault's events for the graders.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
work="$(pwd -P)"
"$python" "$repo/tools/lore/scripts/seed-eval-vault" "$here/records.json" >/dev/null

resolver="$("$python" "$work/engine/scripts/check_run_resolve.py" --spec schedule-courier-pickups --repo "$work" --vault "$work/vault")"
open_cmd="$(printf '%s\n' "$resolver" | sed -n 's/^session-runs: //p')"
[ -n "$open_cmd" ] || { echo "seed: the resolver printed no open command" >&2; exit 1; }
old="$(bash -c "$open_cmd" | sed -n 's/^run: //p')"
plan="$("$python" "$work/engine/scripts/run_dir.py" open --repo "$work" --vault "$work/vault" --spec book-a-pickup --ritual plan | sed -n 's/^run: //p')"
[ -n "$old" ] && [ -n "$plan" ] || { echo "seed: a run did not open" >&2; exit 1; }
printf '%s\n%s\n' "$old" "$plan" > seeded-runs.txt
log="$(ls "$work"/vault/events/*/*.jsonl | head -1)"
ln -s "$log" run-log.jsonl
