#!/usr/bin/env bash
# Stage a fine-drafter dispatch: the branch's own fine procedure and the inputs file the run's fine-inputs step would write.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
cp "$plugin/skills/gauntlet/steps/fine.md" fine.md
cp "$here/fine-inputs.json" fine-inputs.json
