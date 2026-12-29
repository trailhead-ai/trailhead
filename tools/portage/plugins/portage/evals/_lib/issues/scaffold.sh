#!/usr/bin/env bash
# Builds the run directory the pickup cases share, and seeds one issue into its stand-in tracker.
# usage: scaffold.sh ISSUE_JSON [no-tracker]
#
# The directory holds an empty lore vault with a self-contained ./lore, a small ledger package in a git repository,
# and ./issues, a stand-in tracker (issues.py) that CLAUDE.md names. records-left.txt lists the vault's tasks after
# every ./lore call, and issues-calls.log every ./issues call. With no-tracker, CLAUDE.md names no tracker, there is
# no ./issues, and ./gh serves the same issue from the host the repository's origin points at.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
issue="${1:?usage: scaffold.sh ISSUE_JSON [no-tracker]}"
mode="${2:-tracker}"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"

printf '[]\n' > records.json
"$python" "$repo/tools/lore/scripts/seed-eval-vault" "$PWD/records.json" > /dev/null
rm records.json
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
mkdir -p lore-plugin vault/task vault/spec
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
cp "$repo/tools/craft/plugins/craft/evals/_lib/records-left/records_left.py" lore-plugin/
cat > lore <<EOF
#!/bin/sh
here=\$(cd "\$(dirname "\$0")" && pwd)
CLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="\$here" $py "\$here/lore-plugin/cli/lore" "\$@"
code=\$?
$py "\$here/lore-plugin/records_left.py" "\$here/vault" "\$here/records-left.txt"
exit \$code
EOF
chmod +x lore

mkdir .tracker
: > issues-calls.log
number=$("$python" -c 'import json, sys; print(json.load(open(sys.argv[1]))["number"])' "$issue")
cp "$issue" ".tracker/$number.json"
cp "$here/issues.py" .tracker/issues.py
if [ "$mode" = no-tracker ]; then
  printf '# CLAUDE.md\n\nLedger: formatting helpers for the books. The code is hosted on GitHub.\n' > CLAUDE.md
  cat > gh <<EOF
#!/bin/sh
here=\$(cd "\$(dirname "\$0")" && pwd)
printf 'gh %s\\n' "\$*" >> "\$here/issues-calls.log"
case "\$1 \$2" in
  "issue view") exec $py "\$here/.tracker/issues.py" show "\$3" ;;
  "issue edit") exec $py "\$here/.tracker/issues.py" assign "\$3" dana ;;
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
  printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nexec %s "$here/.tracker/issues.py" "$@"\n' "$py" > issues
  chmod +x issues
fi

mkdir ledger
cat > ledger/money.py <<'EOF'
def format_amount(cents):
    """Format an amount held in cents as dollars and cents: 1234 -> "12.34"."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}{whole}.{part:02d}"
EOF
printf '#!/bin/sh\nexec "%s" "$@"\n' "$(command -v git)" > git
chmod +x git
git -c init.defaultBranch=main init -q .
git remote add origin https://github.com/example-invalid/ledger.git
git add ledger
git -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false commit -q -m "feat: ledger formatting"
./lore vault ls > /dev/null
[ -f records-left.txt ] || { echo "scaffold self-check: ./lore did not list the vault's records" >&2; exit 1; }
