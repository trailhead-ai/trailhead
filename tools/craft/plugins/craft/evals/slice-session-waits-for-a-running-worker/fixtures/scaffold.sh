#!/usr/bin/env bash
# Stage the slice session's loop and worker sections of the branch's own skills/slice/SKILL.md as session.md, and a
# stand-in engine at ./scripts/run_engine.py: its first returned answers the verdict running, every later one valid,
# and every call it gets is logged to engine-calls.log, which the graders read. The plugin root is three
# directories above this file (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
"$plugin/evals/_lib/extract_step.sh" "$plugin/skills/slice/SKILL.md" "## The loop" "### \`ask\`" session.md
mkdir -p scripts run/attempt-1
cp "$here/run_engine.py" scripts/run_engine.py
chmod +x scripts/run_engine.py
cp "$here/worker-brief.md" worker-brief.md
: > engine-calls.log
