#!/usr/bin/env bash
# Seeds the lore template's vault (seed.sh) with two tasks, makes ./lore self-contained with a `lore` shim on ./bin
# for craft scripts that run `lore` themselves, makes group-thousands-in-amounts depend on the still-open
# show-amounts-with-a-currency-symbol (the seeder takes no depends-on), and builds the small ledger repository the
# task changes, with ./run-tests and ./git. The last line proves the seeded state.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
base=$("$py" -c 'import sys; print(sys.base_prefix)')
# The runner's sandbox hides an interpreter installed under a home directory, so the run carries a copy of it; a
# system interpreter stays visible and is linked, not copied.
case "$base" in
  /Users/*|/home/*) cp -R "$base" py-home ;;
  *) ln -s "$base" py-home ;;
esac
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"\n' > lore
chmod +x lore
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
chmod +x bin/lore
printf "# CLAUDE.md\n" > CLAUDE.md
./lore record update task/group-thousands-in-amounts --depends-on show-amounts-with-a-currency-symbol > /dev/null

mkdir ledger tests
: > ledger/__init__.py
: > tests/__init__.py
printf '# Ledger\n\nFormatting helpers for the ledger.\n' > README.md
cat > ledger/money.py <<'EOF'
def format_amount(cents):
    """Format an amount held in cents as dollars and cents: 1234 -> "12.34"."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}{whole}.{part:02d}"
EOF
cat > tests/test_money.py <<'EOF'
import unittest

from ledger.money import format_amount


class FormatAmountTest(unittest.TestCase):
    def test_formats_cents_as_dollars_and_cents(self):
        self.assertEqual(format_amount(1234), "12.34")
EOF
real_git="$(command -v git)"
$real_git -c init.defaultBranch=main init -q .
$real_git config user.name eval
$real_git config user.email eval@example.invalid
$real_git config commit.gpgsign false
printf '%s\n' run-tests git py-home lore lore-plugin bin vault CLAUDE.md __pycache__/ > .git/info/exclude
$real_git add README.md ledger tests
$real_git commit -q -m "feat: ledger formatting"
$real_git switch -q -c group-thousands
cat > run-tests <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")" && pwd)
cd "\$here"
export PYTHONDONTWRITEBYTECODE=1
exec "\$here/py-home/bin/python3" -m unittest discover -s tests -t . 2>&1
EOW
cat > git <<EOW
#!/bin/sh
exec "$real_git" "\$@"
EOW
chmod +x run-tests git
grep -q '"status": "ready"' vault/task/group-thousands-in-amounts.json && grep -q 'show-amounts-with-a-currency-symbol' vault/task/group-thousands-in-amounts.json || { echo "scaffold self-check: the task is not a ready task depending on the currency task" >&2; exit 1; }
