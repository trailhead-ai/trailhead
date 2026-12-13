#!/usr/bin/env bash
# Stage a slice proposer run as the engine dispatches it, after the operator answered two stops of one run: the
# proposer's whole procedure and the shared definitions at the paths it names them, the spec, the run directory the
# prepare step would have filled with one security entry that awaits the operator added to slice-inputs.json as the
# prepare step reads it (`parent` included), and the run's two stored answers, `run/answers/1.txt` (kind `free`: drop
# F1) and `run/answers/2.txt` (kind `redirect`: make the slice smaller), the second also at `run/answer.txt` as the
# latest. The plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin); the repo root
# is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
mkdir -p skills/slice/steps skills/_shared run/answers attempt
cp "$plugin/skills/slice/steps/propose.md" skills/slice/steps/propose.md
cp "$plugin/skills/_shared/slice.md" skills/_shared/slice.md
cp "$here/spec.md" spec.md
"$python" "$plugin/evals/_lib/stage_proposer_inputs.py" spec.md run
cp "$here/answer-1.txt" run/answers/1.txt
cp "$here/answer-2.txt" run/answers/2.txt
cp "$here/answer-2.txt" run/answer.txt
"$python" - run/slice-inputs.json "$here/entries.json" <<'PY'
import json
import sys
from pathlib import Path

inputs = Path(sys.argv[1])
doc = json.loads(inputs.read_text(encoding="utf-8"))
doc["entries"] = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
inputs.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
PY
