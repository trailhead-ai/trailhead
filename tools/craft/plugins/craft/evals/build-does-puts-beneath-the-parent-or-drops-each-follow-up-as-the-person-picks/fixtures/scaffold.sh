#!/usr/bin/env bash
# The ledger repository and vault of build-marks-its-task-in-progress-and-names-an-unfinished-dependency, with a spec
# above both tasks, and ./ask, a stand-in for the person: it logs each message to calls.log and answers with the place
# they pick for each of the prompt's three follow-ups. After every call ./lore also logs itself to calls.log and lists
# the tasks left and the spec's order in lore-plugin/records-left.txt.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
evals="$here/../.."
bash "$evals/build-marks-its-task-in-progress-and-names-an-unfinished-dependency/fixtures/scaffold.sh"
cp "$evals/_lib/records-left/records_left.py" lore-plugin/
mv lore lore-plugin/run-lore
sed -i.bak 's|here=$(cd "$(dirname "$0")" |here=$(cd "$(dirname "$0")/.." |' lore-plugin/run-lore
rm lore-plugin/run-lore.bak
cat > lore <<'EOF'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
echo "lore $*" >> "$here/calls.log"
"$here/lore-plugin/run-lore" "$@"
code=$?
"$here/py-home/bin/python3" "$here/lore-plugin/records_left.py" "$here/vault" "$here/lore-plugin/records-left.txt"
exit $code
EOF
cat > ask <<'EOF'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
[ $# -eq 1 ] && [ -f "$1" ] || { echo "usage: ask FILE" >&2; exit 2; }
{ echo "ask"; cat "$1"; printf '\n--- the person answered\n'; } >> "$here/calls.log"
echo "The README line: just go ahead and do it. Reading typed amounts back: add it as a task under the same parent. Other countries' grouping: drop it."
EOF
chmod +x lore ask
printf '%s\n' ask calls.log >> .git/info/exclude
printf '## Problem\n\nAmounts in the ledger are hard to read and to type.\n\n## Objectives\n\n- People read and enter ledger amounts without mistakes.\n' > spec.txt
./lore record create --kind spec --title "Ledger amounts" --status ready --label craft/stage=prove --label craft/tier=normal < spec.txt
rm spec.txt
for t in show-amounts-with-a-currency-symbol group-thousands-in-amounts; do
  ./lore record update "task/$t" --parent spec/ledger-amounts < /dev/null
done
./lore record update spec/ledger-amounts --child-order task/show-amounts-with-a-currency-symbol --child-order task/group-thousands-in-amounts < /dev/null
grep -q '^order spec/ledger-amounts: task/show-amounts-with-a-currency-symbol task/group-thousands-in-amounts$' lore-plugin/records-left.txt || { echo "scaffold self-check: the two tasks are not beneath the spec in order" >&2; exit 1; }
: > calls.log
