#!/usr/bin/env bash
# Stage an answer-reader dispatch: the branch's own reader procedure, the run's design changes and the operator's words.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
cp "$plugin/skills/gauntlet/steps/answer.md" answer.md
cp "$here/design-changes.json" design-changes.json
cp "$here/answer.txt" answer.txt
