#!/usr/bin/env bash
# seed with the unchanged lore template (seed.sh), make ./lore self-contained with a `lore` shim on ./bin for scripts that run `lore`,
# then write a ready spec with AC1 covered and AC2 uncovered, one done slice parent, and six open or folded follow-up entries:
# F1, F2, F3 and F6 carry no verdict (F1-F3 touch the code AC2's slice will change, F6 does not), F4 already carries verdict: keep, F5 is folded into an open task.
# checker-reply.md covers F1 (drop), F2 (keep), F3 (merge into F2) and not F6, so F6 comes back unchecked.
# The last lines prove the shims and the seeded state: check-files must see exactly F1, F2, F3 and F6.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec %s "$here/lore-plugin/cli/lore" "$@"\n' "$py" > lore
chmod +x lore
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
chmod +x bin/lore
printf "# CLAUDE.md\n\n## Project Maturity\n\nearly\n" > CLAUDE.md
cp "$here/checker-reply.md" checker-reply.md
cp -r "$here/tally" tally
SPEC='# Tally count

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

- **F2.** Count hyphenated words once
  - status: open
  - what: the word count splits on whitespace only, so a hyphenated word counts as two
  - where: `tally/counter.py`
  - found: while building Count words

- **F3.** Stop splitting hyphenated words in the counter
  - status: open
  - what: the counter treats the two halves of a hyphenated word as separate words
  - where: `tally/counter.py`
  - found: while building Count words

- **F4.** Name the counter module in the command help
  - status: open
  - what: the command help does not say which module counts the words
  - where: `tally/counter.py`
  - found: while building Count words
  - verdict: keep

- **F5.** Let the export command write to a chosen directory
  - status: folded into task/export-directory-option
  - what: the export command writes only to the current directory
  - where: `tally/export.py`
  - found: while building Count words

- **F6.** Sort the stop-word list alphabetically
  - status: open
  - what: the stop-word list is in no order, so a reader cannot find a word in it
  - where: `tally/config.py`
  - found: while building Count words
'
printf '%s\n' "$SPEC" | ./lore record create --kind spec --title 'Tally count' --status ready >/dev/null
printf '**Value claim:** You can count the words in a text file.\n\n**Covers:** AC1\n' | ./lore record create --kind task --title 'Count words' --status done --related spec=tally-count --label craft/slice-parent >/dev/null
printf '**Value claim:** Let the export command write to a chosen directory.\n' | ./lore record create --kind task --title 'Export directory option' --status open >/dev/null
check_dir=$(mktemp -d)
got=$(PATH="$PWD/bin:$PATH" "$py" "$repo/tools/craft/plugins/craft/scripts/found_work.py" check-files --spec spec/tally-count --vault eval --dir "$check_dir")
[ "$got" = "check-files: 4 items" ] || { echo "scaffold self-check: expected 'check-files: 4 items', got '$got'" >&2; exit 1; }
"$py" -c 'import json,sys; ids=[i["id"] for i in json.load(open(sys.argv[1]+"/items.json"))]; sys.exit(0 if ids==["F1","F2","F3","F6"] else "items "+repr(ids))' "$check_dir"
rm -r "$check_dir"
