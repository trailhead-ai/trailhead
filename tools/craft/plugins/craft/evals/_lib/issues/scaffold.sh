#!/usr/bin/env bash
# Builds the run directory the issue cases share, and seeds one issue into its stand-in tracker.
# usage: scaffold.sh ISSUE_JSON [no-tracker]
#
# The directory holds an empty lore vault with a self-contained ./lore (and a `lore` shim on ./bin for craft scripts
# that run lore themselves), the ledger package of build-trees as a repository on branch group-thousands with ./run-tests and ./git, and
# ./issues, a stand-in tracker (issues.py) that CLAUDE.md names. records-left.txt lists the vault's tasks after every
# ./lore call, and issues-calls.log every ./issues call. With no-tracker, CLAUDE.md names no tracker, there is no
# ./issues, and ./gh serves the same issue from the host the repository's origin points at.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
issue="${1:?usage: scaffold.sh ISSUE_JSON [no-tracker]}"
mode="${2:-tracker}"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
bash "$here/../build-trees/scaffold.sh" ledger
printf '[]\n' > records.json
"$python" "$repo/tools/lore/scripts/seed-eval-vault" "$PWD/records.json" > /dev/null
rm records.json
mkdir -p lore-plugin bin vault/task vault/spec
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
cp "$here/../records-left/records_left.py" lore-plugin/
cat > lore <<'EOF'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
CLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"
code=$?
"$here/py-home/bin/python3" "$here/lore-plugin/records_left.py" "$here/vault" "$here/records-left.txt"
exit $code
EOF
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
chmod +x lore bin/lore

mkdir .tracker
: > issues-calls.log
number=$("$python" -c 'import json, sys; print(json.load(open(sys.argv[1]))["number"])' "$issue")
cp "$issue" ".tracker/$number.json"
cp "$here/issues.py" .tracker/issues.py
if [ "$mode" = no-tracker ]; then
  printf '# CLAUDE.md\n\nLedger: formatting helpers for the books. The code is hosted on GitHub.\n' > CLAUDE.md
  cat > gh <<'EOF'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
printf 'gh %s\n' "$*" >> "$here/issues-calls.log"
case "$1 $2" in
  "issue view") exec "$here/py-home/bin/python3" "$here/.tracker/issues.py" show "$3" ;;
  "issue edit") exec "$here/py-home/bin/python3" "$here/.tracker/issues.py" assign "$3" dana ;;
  *) echo "gh: not available in this run" >&2; exit 1 ;;
esac
EOF
  chmod +x gh
else
  cat > CLAUDE.md <<'EOF'
# CLAUDE.md

Ledger: formatting helpers for the books.

Work to be done is kept in our issue tracker. Reach it with `./issues` in this directory; `./issues --help` says how.
EOF
  cat > issues <<'EOF'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
exec "$here/py-home/bin/python3" "$here/.tracker/issues.py" "$@"
EOF
  chmod +x issues
fi

real_git="$(command -v git)"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$real_git" > git
chmod +x git
$real_git -c init.defaultBranch=main init -q .
$real_git config user.name eval
$real_git config user.email eval@example.invalid
$real_git config commit.gpgsign false
$real_git remote add origin https://github.com/example-invalid/ledger.git
printf '%s\n' run-tests run-tests.log git gh issues py-home lore lore-plugin trailhead bin vault .tracker issues-calls.log records-left.txt CLAUDE.md __pycache__/ > .git/info/exclude
$real_git add README.md ledger tests
$real_git commit -q -m "feat: ledger formatting"
$real_git switch -q -c group-thousands
./lore vault ls > /dev/null
[ -f records-left.txt ] || { echo "scaffold self-check: ./lore did not list the vault's records" >&2; exit 1; }
