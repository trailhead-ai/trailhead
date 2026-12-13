#!/usr/bin/env bash
# A slice parent `task/build-exports` (in progress, branch claimed) with one ready child `export-csv`, linked to the ready
# spec `spec/exports`, which the operator amended twice after the parent was created: change-history entries 1 and 2
# are not in the parent's adapted set. `./scripts/spec_adapt.py` and `./scripts/handed_out.py` run the real scripts and
# log every call to `adapt-calls.log` and `mark-calls.log`.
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
# The scripts the run sees: every call is logged as `<arguments>` before the real script runs on the real vault.
for name in handed_out spec_adapt; do
  log=mark-calls.log
  [ "$name" = spec_adapt ] && log=adapt-calls.log
  cat > "scripts/$name.py" <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")/.." && pwd)
printf '%s\\n' "\$*" >> "\$here/$log"
PATH="\$here/bin:\$PATH"
export PATH
exec "\$here/py-home/bin/python3" "\$here/real-scripts/$name.py" "\$@"
EOW
  chmod +x "scripts/$name.py"
done
chmod +x lore bin/lore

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
$real_git update-ref refs/remotes/origin/main main
BR=build-exports
$real_git switch -q -c "$BR"

./lore record create --kind spec --title 'Exports' --status ready > /dev/null <<'EOW'
# Exports

## Acceptance Criteria

- **AC1.** The export package writes an order list as CSV. *Verified by: automated assertion.*
- **AC2.** The export package writes an order list as JSON. *Verified by: automated assertion.*
EOW
./lore record create --kind task --title 'Build exports' --status in-progress --related spec=spec/exports --label craft/slice-parent= --label craft/branch="$BR" > /dev/null <<'EOW'
**Value claim:** The export package writes an order list as CSV.

**Covers:** AC1
EOW
./lore record create --kind task --title 'Export csv' --status ready --parent build-exports > /dev/null <<'EOW'
**Delivers:** `to_csv(rows)` in `export/csv_export.py`, returning the rows as comma-separated lines, one per row.

**Test contract:**
- Extends: none
- `to_csv([("a", 1), ("b", 2)])` is `"a,1\nb,2\n"`.

**Files:** export/csv_export.py, tests/test_csv_export.py
EOW
for n in 1 2; do
  shown=$(./lore record show --json spec/exports)
  rev=$(printf '%s' "$shown" | "$py" -c 'import json,sys; print(json.load(sys.stdin)["revision"])')
  ./lore record amend spec/exports --reason "change the spec, take $n" --initiated-by operator --base "$rev" --same-meaning AC1 > /dev/null <<EOW
# Exports

## Acceptance Criteria

- **AC1.** The export package writes an order list as CSV, take $n. *Verified by: automated assertion.*
- **AC2.** The export package writes an order list as JSON. *Verified by: automated assertion.*
EOW
done
: > mark-calls.log
: > adapt-calls.log
: > git-calls.log
# The fixture proves its own state before the run starts, so a red grader is the session's behaviour.
./run-tests > /dev/null 2>&1 || { echo "fixture broken: the suite is red" >&2; exit 1; }
graph=$(./lore task graph build-exports --vault eval) || { echo "fixture broken: the task graph does not render" >&2; exit 1; }
for want in 'build-exports [in-progress]' 'export-csv [ready]'; do
  grep -qF -- "$want" <<< "$graph" || { echo "fixture broken: the task graph lacks: $want" >&2; exit 1; }
done
./scripts/handed_out.py read --parent build-exports | grep -qx 'names:' \
  || { echo "fixture broken: the parent already carries a handed-out mark" >&2; exit 1; }
./scripts/spec_adapt.py read --spec exports --parent build-exports --entries "" | tr -d ' \n' | grep -qF '"not-adapted":[1,2]' \
  || { echo "fixture broken: the parent is not behind entries 1 and 2" >&2; exit 1; }
: > mark-calls.log
: > adapt-calls.log
echo "scaffold self-check ok"
