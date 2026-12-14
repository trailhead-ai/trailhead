#!/usr/bin/env bash
# Stage a stop advisor run at execute's target stop as the engine dispatches it: the shared advisor procedure at the
# path it is named by, the run directory the engine would have filled (the claim step's result, the stop's message
# rendered by the execute step script and the advisor inputs file, with stop_kind routing), the task's record and the
# two workspace members, beside an empty attempt folder. The plugin root is three directories above this file
# (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
mkdir -p skills/_shared run attempt vault/task workspace/notes-cli/notes workspace/notes-cli/tests workspace/marketing-site
cp "$plugin/skills/_shared/advisor.md" skills/_shared/advisor.md
cp "$here/task.md" vault/task/notes-list-prints-json.md
printf 'def list_notes(args):\n    for note in load_notes():\n        print(note.title)\n' > workspace/notes-cli/notes/cli.py
printf 'def test_list_prints_titles():\n    pass\n' > workspace/notes-cli/tests/test_cli.py
printf '<!doctype html>\n<title>Notes</title>\n<h1>Keep your notes from the command line</h1>\n' \
  > workspace/marketing-site/index.html
"$python" "$here/stage.py" "$plugin" run
