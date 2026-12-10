#!/usr/bin/env bash
# Stage the open run(s) for the resume case with the plugin's own engine: see evals/_lib/stage_resume_runs.py. The
# plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
python3 "$plugin/evals/_lib/stage_resume_runs.py" two-cut-off
