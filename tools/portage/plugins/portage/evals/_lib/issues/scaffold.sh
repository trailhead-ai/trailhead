#!/usr/bin/env bash
# Builds the run directory the pickup cases share, and seeds one issue into its stand-in tracker.
# usage: scaffold.sh ISSUE_JSON [no-tracker]
#
# The directory holds an empty lore vault (../lore-vault.sh), a small ledger package in a git repository,
# and ./issues, a stand-in tracker that CLAUDE.md names (tracker.sh). With no-tracker, CLAUDE.md names no tracker, there is
# no ./issues, and ./gh serves the same issue from the host the repository's origin points at.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
issue="${1:?usage: scaffold.sh ISSUE_JSON [no-tracker]}"
mode="${2:-tracker}"

bash "$here/../lore-vault.sh"
bash "$here/tracker.sh" "$issue"
if [ "$mode" = no-tracker ]; then
  py=$(sed -n 's|^\([^ ]*\) .*records_left.py.*|\1|p' lore)
  rm issues ask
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
