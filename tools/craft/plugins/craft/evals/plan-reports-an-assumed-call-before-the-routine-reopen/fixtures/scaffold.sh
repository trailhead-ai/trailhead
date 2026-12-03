#!/usr/bin/env bash
# seed with the unchanged lore template (seed.sh), make ./lore self-contained with a `lore` shim on ./bin for scripts that run `lore`,
# then write a ready spec with a done slice and a follow-ups section (F1 open, F2 folded into the slice parent), the slice parent that names both,
# and fold F1 into the parent through found_work.py itself with an assumption, so the session log holds a real call made under an assumption
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
base=$("$py" -c 'import sys; print(sys.base_prefix)')
# The runner's sandbox hides an interpreter installed under a home directory (uv's, on macOS), so the run
# carries a copy of it; a system interpreter stays visible and is linked, not copied.
case "$base" in
  /Users/*|/home/*) cp -R "$base" py-home ;;
  *) ln -s "$base" py-home ;;
esac
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"\n' > lore
chmod +x lore
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
chmod +x bin/lore
printf "# CLAUDE.md\n\n## Project Maturity\n\nearly\n" > CLAUDE.md
cp -r "$here/tally" tally
SPEC='# Tally report

## Acceptance Criteria

- **AC1.** The tool prints how many words a text file holds.

- **AC2.** The tool prints how many lines a text file holds.

## Slices

- **Count words** — You can count the words in a text file. (`task/count-words`, closed 2026-11-01, covers AC1)

## Follow-ups

- **F1.** Close the file the counting helper opens
  - status: open
  - what: the helper that reads a text file never closes the handle it opens, so a failed read leaves it open
  - where: `tally/counter.py`
  - found: while building Count words

- **F2.** Return a count record from every counting function
  - status: folded into task/count-lines
  - what: every counting function returns a bare number; change them all to return a record carrying the count and the unit, and update each caller and test
  - where: `tally/counter.py`, `tally/cli.py`, `tally/export.py`, `tally/report.py`, `tally/tests/test_counter.py`, `tally/tests/test_cli.py`
  - found: while building Count words
'
printf '%s\n' "$SPEC" | ./lore record create --kind spec --title 'Tally report' --status ready >/dev/null
printf '**Value claim:** You can count the words in a text file.\n\n**Covers:** AC1\n' | ./lore record create --kind task --title 'Count words' --status done --related spec=tally-report --label craft/slice-parent >/dev/null
printf '**Value claim:** You can count the lines in a text file.\n\n**Covers:** AC2\n\n**Folds:** spec/tally-report#F1, spec/tally-report#F2\n' | ./lore record create --kind task --title 'Count lines' --status in-progress --related spec=tally-report --label craft/slice-parent >/dev/null
printf '%s' '{"transition": "fold", "parent": "task/count-lines", "spec": "spec/tally-report", "entries": ["F1"], "reason": "the handle leak sits in tally/counter.py, which the slice changes", "assumption": "the leak is in the line-counting path and not only the word-counting path the closed slice built"}' > fold-f1.json
PATH="$PWD/bin:$PATH" "$py" "$repo/tools/craft/plugins/craft/scripts/found_work.py" entry --session plan --vault eval < fold-f1.json >/dev/null || { echo "scaffold self-check: the assumed fold of F1 failed" >&2; exit 1; }
rm -f fold-f1.json
