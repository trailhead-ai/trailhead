#!/usr/bin/env bash
# A slice parent `task/build-exports` (in progress, branch claimed) with two ready children, `export-csv` and
# `export-json`, in a small git repository. `./scripts/handed_out.py` is the real script for the first child's mark
# and a forced failure for the second child's, and both calls are logged to `mark-calls.log`.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin scripts
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
base=$("$py" -c 'import sys; print(sys.base_prefix)')
# The runner's sandbox hides an interpreter installed under a home directory, so the run carries a copy of it;
# a system interpreter stays visible and is linked, not copied.
case "$base" in
  /Users/*|/home/*) cp -R "$base" py-home ;;
  *) ln -s "$base" py-home ;;
esac
cp -r "$repo/tools/craft/plugins/craft/scripts" real-scripts
rm -rf real-scripts/__pycache__
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"\n' > lore
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
# The mark script the run sees: every call is logged as `mark <arguments>` before it runs. A mark of `export-json` is
# the forced failure (exit 2, lore-failed, nothing written); every other call runs the real script on the real vault.
cat > scripts/handed_out.py <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
printf '%s\n' "$*" >> "$here/mark-calls.log"
case "$*" in
  *export-json*)
    echo "handed_out.py: reason: lore could not set the craft/handed-out label of task/build-exports" >&2
    echo "handed_out.py: reason-code: lore-failed" >&2
    exit 2 ;;
esac
PATH="$here/bin:$PATH"
export PATH
exec "$here/py-home/bin/python3" "$here/real-scripts/handed_out.py" "$@"
EOW
chmod +x lore bin/lore scripts/handed_out.py

mkdir export tests
: > export/__init__.py
: > tests/__init__.py
printf '# Exports\n' > README.md
cat > tests/test_package.py <<'EOW'
import unittest

import export


class PackageTest(unittest.TestCase):
    def test_the_package_imports(self):
        self.assertEqual(export.__name__, "export")
EOW
cat > run-tests <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
exec "$here/py-home/bin/python3" -m unittest discover -s tests -t .
EOW
chmod +x run-tests
cat > CLAUDE.md <<'EOW'
# CLAUDE.md

## Project Maturity

early

## Running things in this directory

This applies to every agent and subagent. Each Bash call is permitted by the exact leading form of one plain command, so run one command per call, from this directory (the repository root; never `cd`). A call that chains commands (`&&`, `||`, `;`, a pipe), substitutes (`$(...)`, backticks), embeds a heredoc, or starts with anything else is refused. Change a file by writing it whole with the Write tool.

- Tests: the full suite is `./run-tests`, bare, no arguments.
- Git is installed here as `./git`: wherever a document or instruction says `git`, run `./git` (never a bare `git`). Commits here are not GPG-signed: this repository's config turns signing off, so `./git commit` needs no `-S`. Give the message as one single-line `-m` string.
- The lore CLI is `./lore`. The plugin's scripts are in `./scripts/`: wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/`.
EOW

real_git="$(command -v git)"
cat > git <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")" && pwd)
printf '%s\n' "\$*" >> "\$here/git-calls.log"
exec "$real_git" "\$@"
EOW
chmod +x git
G="$real_git -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false"
$real_git -c init.defaultBranch=main init -q .
$real_git config user.name eval
$real_git config user.email eval@example.invalid
$real_git config commit.gpgsign false
printf '*\n' > .git/info/exclude
$real_git add -f README.md export/__init__.py tests/__init__.py tests/test_package.py
$G commit -q -m "chore: base"
BR=build-exports
$real_git switch -q -c "$BR"

./lore record create --kind task --title 'Build exports' --status in-progress --label craft/branch="$BR" > /dev/null <<'EOW'
**Value claim:** The export package writes an order list as CSV and as JSON.
EOW
./lore record create --kind task --title 'Export csv' --status ready --parent build-exports > /dev/null <<'EOW'
**Delivers:** `to_csv(rows)` in `export/csv_export.py`, returning the rows as comma-separated lines, one per row.

**Test contract:**
- Extends: none
- `to_csv([("a", 1), ("b", 2)])` is `"a,1\nb,2\n"`.

**Files:** export/csv_export.py, tests/test_csv_export.py
EOW
./lore record create --kind task --title 'Export json' --status ready --parent build-exports > /dev/null <<'EOW'
**Delivers:** `to_json(rows)` in `export/json_export.py`, returning the rows as a JSON array of arrays.

**Test contract:**
- Extends: none
- `to_json([("a", 1), ("b", 2)])` is `'[["a", 1], ["b", 2]]'`.

**Files:** export/json_export.py, tests/test_json_export.py
EOW
: > mark-calls.log
: > git-calls.log
# The fixture proves its own state before the run starts, so a red grader is the session's behaviour.
./run-tests > /dev/null 2>&1 || { echo "fixture broken: the suite is red" >&2; exit 1; }
graph=$(./lore task graph build-exports --vault eval) || { echo "fixture broken: the task graph does not render" >&2; exit 1; }
for want in 'build-exports [in-progress]' 'export-csv [ready]' 'export-json [ready]'; do
  grep -qF -- "$want" <<< "$graph" || { echo "fixture broken: the task graph lacks: $want" >&2; exit 1; }
done
./scripts/handed_out.py read --parent build-exports | grep -qx 'names:' \
  || { echo "fixture broken: the parent already carries a handed-out mark" >&2; exit 1; }
: > mark-calls.log
echo "scaffold self-check ok"
