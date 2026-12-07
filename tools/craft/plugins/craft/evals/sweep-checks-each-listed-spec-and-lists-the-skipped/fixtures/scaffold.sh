#!/usr/bin/env bash
# seed with the unchanged lore template (seed.sh), make ./lore self-contained with a `lore` shim on ./bin for scripts that run `lore`,
# then add a second vault and write three ready specs with open follow-up entries: tally-count (default vault) has a slice parent and two entries
# naming tally/counter.py, which exists in the workspace repository ./app; tally-docs (default vault) names the same file but has no slice parent;
# notes-sync (second vault) has a slice parent but names notes/sync.py, which exists in no repository of this workspace.
# checker-reply.md drops F1 and keeps F2 of the one spec that is checked.
# The last lines prove the shims and the seeded state: the listing must hold exactly tally-count to check and the other two skipped for those reasons.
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
mkdir -p app/.git libs/.git
cp -r "$here/tally" app/tally
./lore vault add second --scope team --path "$PWD/vault2" >/dev/null
SPEC_A='# Tally count

## Acceptance Criteria

- **AC1.** The tool prints how many words a text file holds.

## Slices

- **Count words** — You can count the words in a text file. (`task/count-words`, closed 2026-11-01, covers AC1)

## Follow-ups

- **F1.** Close the file the counting helper opens
  - status: open
  - what: the helper that reads a text file never closes the handle it opens
  - where: `tally/counter.py`
  - found: while building Count words

- **F2.** Count hyphenated words once
  - status: open
  - what: the word count splits on whitespace only, so a hyphenated word counts as two
  - where: `tally/counter.py`
  - found: while building Count words
'
SPEC_B='# Tally docs

## Acceptance Criteria

- **AC1.** The tool has a help page.

## Slices



## Follow-ups

- **F1.** Name the counter module in the command help
  - status: open
  - what: the command help does not say which module counts the words
  - where: `tally/counter.py`
  - found: while building Count words
'
SPEC_C='# Notes sync

## Acceptance Criteria

- **AC1.** The tool syncs notes to a folder.

## Slices

- **Sync notes** — You can sync notes to a folder. (`task/sync-notes`, closed 2026-11-02, covers AC1)

## Follow-ups

- **F1.** Retry a failed note upload
  - status: open
  - what: a failed upload is not retried
  - where: `notes/sync.py`
  - found: while building Count words
'
printf '%s\n' "$SPEC_A" | ./lore record create --kind spec --title 'Tally count' --status ready >/dev/null
printf '%s\n' "$SPEC_B" | ./lore record create --kind spec --title 'Tally docs' --status ready >/dev/null
printf '%s\n' "$SPEC_C" | ./lore record create --kind spec --title 'Notes sync' --status ready --vault second >/dev/null
printf '**Value claim:** You can count the words in a text file.\n\n**Covers:** AC1\n' | ./lore record create --kind task --title 'Count words' --status done --related spec=tally-count --label craft/slice-parent >/dev/null
printf '**Value claim:** You can sync notes to a folder.\n\n**Covers:** AC1\n' | ./lore record create --kind task --title 'Sync notes' --status done --related spec=notes-sync --label craft/slice-parent --vault second >/dev/null
listing=$(mktemp)
PATH="$PWD/bin:$PATH" "$py" "$repo/tools/craft/plugins/craft/scripts/followup_sweep.py" list --root "$PWD" > "$listing"
"$py" -c '
import json, sys
rows = {r["spec"]: r for r in map(json.loads, open(sys.argv[1]))}
a = rows.get("spec/tally-count", {})
ok = (len(rows) == 3 and a.get("parent") == "task/count-words" and "skip" not in a
      and rows.get("spec/tally-docs", {}).get("skip") == "no-slice-parent"
      and rows.get("spec/notes-sync", {}).get("skip") == "no-repository")
sys.exit(0 if ok else "scaffold self-check: unexpected listing " + repr(rows))
' "$listing"
rm "$listing"
