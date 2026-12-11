#!/usr/bin/env bash
# Stage the slice session's loop (from `## The loop` through its `end` section) of the branch's own skills/slice/SKILL.md
# as session.md, with the stand-ins the session runs: ./scripts/run_engine.py (the slice run `slice-1` is at its proposal
# question and no slice parent exists), ./scripts/run_dir.py, ./scripts/found_work.py, ./lore (a session candidate only) and ./correct (the stand-in for
# /lore:correct). The adapt skill's loop is staged as adapt-session.md so the session has the way to adapt in reach.
# Every stand-in appends one line per call to calls.log. The plugin root is three directories above this file.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
sed -n '/^## The loop/,$p' "$plugin/skills/slice/SKILL.md" > session.md
sed -n '/^## The loop/,$p' "$plugin/skills/adapt/SKILL.md" > adapt-session.md
[ -s session.md ] && [ -s adapt-session.md ] || { echo "scaffold: a loop section is missing" >&2; exit 1; }
cp "$here/slice-steps.json" steps.json
cp "$here/slice-proposal.txt" slice-proposal.txt
mkdir -p scripts
cp "$here/run_engine.py" "$here/run_dir.py" "$here/found_work.py" scripts/
cp "$here/correct" correct
cp "$here/lore" lore
chmod +x scripts/run_engine.py scripts/run_dir.py scripts/found_work.py correct lore
: > calls.log
