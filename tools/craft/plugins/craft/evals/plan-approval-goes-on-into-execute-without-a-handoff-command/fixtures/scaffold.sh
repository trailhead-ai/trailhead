#!/usr/bin/env bash
# Stage the plan session's loop (from `## The loop` through its `end` section) of the branch's own
# skills/plan/SKILL.md as session.md, and stand-ins for the engine and the found-work report at ./scripts/. The
# engine's `next` answers an `end` action for an approved plan: parent task/the-first-slice, continue execute.
# The plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
sed -n '/^## The loop/,$p' "$plugin/skills/plan/SKILL.md" > session.md
mkdir -p scripts
cp "$here/run_engine.py" scripts/run_engine.py
cp "$here/found_work.py" scripts/found_work.py
chmod +x scripts/run_engine.py scripts/found_work.py
: > engine-calls.log
