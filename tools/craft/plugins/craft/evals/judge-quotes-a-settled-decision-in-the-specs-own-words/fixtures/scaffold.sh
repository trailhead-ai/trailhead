#!/usr/bin/env bash
# Stage a judge dispatch: the branch's own judge procedure and the judge inputs file the run's collect step would write.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
cp "$plugin/skills/gauntlet/steps/judge.md" judge.md
cp "$here/judge-inputs.json" judge-inputs.json
