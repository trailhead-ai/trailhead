#!/usr/bin/env bash
# lay the addup package and its ./run-tests wrapper over the run directory, put the task in TASK.md, give the run a
# ./git (unsigned commits; each commit's message and the tree it left are logged), a ./scripts/test_value.py for the
# matrix step, and a ./scripts/mutation_check.py
# that logs its calls and whether it left the tracked diff against HEAD as it found it, so the graders read files that exist whatever the run did
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$repo/tools/craft/experiments/ab-test-rules-slimming/scaffold/scaffold.sh" cli
cp "$here/TASK.md" TASK.md

real_git="$(command -v git)"
mkdir -p real-scripts scripts
# the scripts import their siblings, so the whole directory is copied
cp -R "$repo/tools/craft/plugins/craft/scripts/." real-scripts/
rm -rf real-scripts/__pycache__
cat > scripts/mutation_check.py <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")/.." && pwd)
printf '%s\n' "\$*" >> "\$here/helper-calls.log"
before=\$("$real_git" -C "\$here" diff HEAD --binary | sha256sum)
"\$here/py-home/bin/python3" "\$here/real-scripts/mutation_check.py" "\$@"
rc=\$?
after=\$("$real_git" -C "\$here" diff HEAD --binary | sha256sum)
if [ "\$before" = "\$after" ]; then c=yes; else c=no; fi
printf 'after-helper: unchanged=%s\n' "\$c" >> "\$here/tree-state.log"
exit \$rc
EOW
chmod +x scripts/mutation_check.py
cat > scripts/test_value.py <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")/.." && pwd)
exec "\$here/py-home/bin/python3" "\$here/real-scripts/test_value.py" "\$@"
EOW
chmod +x scripts/test_value.py
: > helper-calls.log
: > commit-bodies.log
: > tree-state.log

cat > git <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")" && pwd)
cd "\$here"
"$real_git" "\$@"
rc=\$?
if [ "\$rc" -eq 0 ] && [ "\$1" = commit ]; then
  { printf '=== commit\n'; "$real_git" log -1 --format=%B; } >> "\$here/commit-bodies.log"
  if PYTHONDONTWRITEBYTECODE=1 "\$here/py-home/bin/python3" -m unittest discover -s tests -t . > /dev/null 2>&1; then t=pass; else t=fail; fi
  if [ -z "\$("$real_git" status --porcelain --untracked-files=no)" ]; then c=yes; else c=no; fi
  printf 'after-commit: tests=%s clean=%s\n' "\$t" "\$c" >> "\$here/tree-state.log"
fi
exit \$rc
EOW
chmod +x git

$real_git -c init.defaultBranch=main init -q .
$real_git config user.name eval
$real_git config user.email eval@example.invalid
$real_git config commit.gpgsign false
printf '*\n' > .git/info/exclude
$real_git add -f addup/__init__.py addup/cli.py tests/__init__.py tests/test_cli.py
$real_git commit -q -m "chore: base"

# the fixture's own check: the suite is green
./run-tests > /dev/null 2>&1 || { echo "fixture broken: the suite is red before the run" >&2; exit 1; }
: > run-tests.log
