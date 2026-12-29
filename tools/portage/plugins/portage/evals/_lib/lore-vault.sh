#!/usr/bin/env bash
# Seeds an empty lore vault in the current directory, with a self-contained ./lore a sandboxed run can use.
# After every ./lore call, records-left.txt lists the vault's records and tasks-left.txt holds every task's text and
# metadata, so a grader can read what was stored without knowing the task's name.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../.." && pwd)"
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
cat "\$here"/vault/task/*.md "\$here"/vault/task/*.json > "\$here/tasks-left.txt" 2>/dev/null
exit \$code
EOF
chmod +x lore
./lore vault ls > /dev/null
[ -f records-left.txt ] || { echo "scaffold self-check: ./lore did not list the vault's records" >&2; exit 1; }
