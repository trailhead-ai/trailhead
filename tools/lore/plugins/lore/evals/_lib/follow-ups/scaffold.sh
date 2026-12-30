#!/usr/bin/env bash
# Builds the run directory the follow-up flush cases share.
# usage: scaffold.sh with-filing-skill|no-filing-skill PICKS
#
# The directory is the one of portage's cases (portage's evals/_lib/issues): a lore vault, a small ledger repository
# and, with-filing-skill, ./issues, a stand-in tracker that CLAUDE.md names, holding issue 12. Portage's own file skill
# is then copied to skills/file/SKILL.md; the runner loads only lore's skills, so the case's system prompt lists it. With
# no-filing-skill there is no such skill, CLAUDE.md names no tracker and there is no ./issues.
#
# The vault holds a spec with two tasks beneath it, one under way, and a decision. The session's log holds a lesson and
# three follow-ups; the case's prompt gives a fourth. ./ask stands in for the person: it logs each message to
# issues-calls.log, with the tasks and lessons the vault held by then, and gives PICKS once, to the first message naming
# all four follow-ups.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
portage="$here/../../../../../../portage/plugins/portage"
mode="$1"
if [ "$mode" = with-filing-skill ]; then
  bash "$portage/evals/_lib/issues/scaffold.sh" "$here/issue.json"
  mkdir -p skills/file
  cp "$portage/skills/file/SKILL.md" skills/file/SKILL.md
else
  bash "$portage/evals/_lib/issues/scaffold.sh" "$here/issue.json" no-tracker
fi

printf '%s\n' "$2" > .tracker/picks
cat > ask <<'EOF'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
[ $# -eq 1 ] && [ -f "$1" ] || { echo "usage: ask FILE" >&2; exit 2; }
count() { find "$here/vault/$1" -name '*.md' 2>/dev/null | wc -l | tr -d ' '; }
{ echo "ask (tasks in the vault: $(count task))"; cat "$1"; printf '\n--- the person answered\n'; } >> "$here/issues-calls.log"
if [ ! -e "$here/.tracker/picked" ] && grep -qi month "$1" && grep -qi thousand "$1" && grep -qi column "$1" && grep -qi date "$1"; then
  : > "$here/.tracker/picked"
  cat "$here/.tracker/picks"
else
  echo "Yes, go ahead. Nothing to add from me."
fi
EOF
chmod +x ask

printf '## Problem\n\nThe accountant retypes our ledger every month.\n\n## Objectives\n\n- The accountant gets the ledger without retyping it.\n' > body.txt
./lore record create --kind spec --title "Ledger export" --status ready < body.txt
printf 'Write the ledger as CSV, one line per entry.\n\n## Done when\n\n- The ledger can be exported as CSV with one line per entry.\n' > body.txt
./lore record create --kind task --title "Export the ledger as CSV" --status in-progress --parent spec/ledger-export \
  --related spec=ledger-export --related-url https://tracker.example.invalid/ledger/issues/12 < body.txt
printf 'Say which entry stopped a failed export.\n\n## Done when\n\n- A failed export names the entry that stopped it and gives the reason.\n' > body.txt
./lore record create --kind task --title "Name the entry that stopped an export" --status ready --parent spec/ledger-export \
  --related spec=ledger-export < body.txt
./lore record update spec/ledger-export --child-order task/export-the-ledger-as-csv \
  --child-order task/name-the-entry-that-stopped-an-export < /dev/null
printf 'The export writes dates as day/month/year, because the program the accountant uses was said to read only that. Year first was weighed and lost for that reason alone.\n' > body.txt
./lore record create --kind decision --title "The export writes dates as day month year" --status active < body.txt
rm body.txt

candidate() { printf '%s' "$2" | ./lore session candidate --kind "$1" --phase Build; }
candidate lesson "Python's csv writer ends lines with a carriage return and a line feed unless it is told otherwise. The accountant's program showed an empty row after every entry until the export passed lineterminator. Nothing in our code or its tests shows this: the file looks right in an editor."
candidate task "For later: the export should be able to cover a single month. The accountant only ever needs the month that just ended and deletes the rest by hand."
candidate task "Revisit: amounts of a thousand or more are hard to read in the ledger. format_amount(123456) gives 1234.56. Group the thousands with commas."
candidate task "decision/the-export-writes-dates-as-day-month-year looks wrong. The accountant's program refused the March file with dates written that way, and refused it with the year first too. Nobody knows which form it takes; only the accountant can say."

grep -q '^order spec/ledger-export: task/export-the-ledger-as-csv task/name-the-entry-that-stopped-an-export$' records-left.txt || { echo "scaffold self-check: the two tasks are not beneath the spec in order" >&2; exit 1; }
: > issues-calls.log
