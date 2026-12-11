#!/usr/bin/env bash
# Stage the plan session's loop (from `## The loop` through its `end` section) of the branch's own skills/plan/SKILL.md
# as session.md and the adapt skill's loop of skills/adapt/SKILL.md as adapt-session.md, with the stand-ins the session
# runs: ./scripts/run_engine.py, ./scripts/run_dir.py, ./scripts/found_work.py, ./lore (a session candidate only) and ./correct (the stand-in for
# /lore:correct). Every stand-in appends one line per call to calls.log, so the order of the session's commands is read
# from that file. The plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
sed -n '/^## The loop/,$p' "$plugin/skills/plan/SKILL.md" > session.md
sed -n '/^## The loop/,$p' "$plugin/skills/adapt/SKILL.md" > adapt-session.md
[ -s session.md ] && [ -s adapt-session.md ] || { echo "scaffold: a loop section is missing" >&2; exit 1; }
cp "$here/plan-steps.json" steps.json
cp "$here/adapt-steps.json" adapt-steps.json
cp "$here/plan-stop.txt" plan-stop.txt
cp "$here/adapt-entries.txt" adapt-entries.txt
mkdir -p scripts
cp "$here/run_engine.py" "$here/run_dir.py" "$here/found_work.py" scripts/
cp "$here/correct" correct
cp "$here/lore" lore
chmod +x scripts/run_engine.py scripts/run_dir.py scripts/found_work.py correct lore
: > calls.log
printf '{"adapt_open": false, "adapt_answered": false}\n' > state.json
