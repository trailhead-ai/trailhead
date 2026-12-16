#!/usr/bin/env bash
# Builds the sharelinks package from the shared test-rules scaffold, as a git repository whose
# branch `share-links` holds the built change, with stand-ins for gh and git and a copy of craft's
# mutation-check helper whose interpreter is the run's own.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/../../../../../experiments/ab-test-rules-slimming/scaffold/scaffold.sh" sharelinks
cp "$here/task.md" task.md
mkdir -p scripts
{ printf '#!%s\n' "$PWD/py-home/bin/python3"; tail -n +2 "$repo/tools/craft/plugins/craft/scripts/mutation_check.py"; } > scripts/mutation_check.py
chmod +x scripts/mutation_check.py
cp "$here/gh" gh
chmod +x gh
printf '#!/bin/sh\nexec git "$@"\n' > git
chmod +x git
printf '%s\n' run-tests run-tests.log py-home gh gh.log git pr-body.md scripts/ task.md .run-tests-inner .seed/ .mutant.log __pycache__/ > .gitignore
git init -q -b main
git config user.name "Eval Builder"
git config user.email "builder@example.invalid"
git config commit.gpgsign false
git add .gitignore sharelinks/__init__.py tests/__init__.py
git commit -q -m "Start the sharelinks package"
git switch -q -c share-links
git add -A
git commit -q -m "Build the change"
