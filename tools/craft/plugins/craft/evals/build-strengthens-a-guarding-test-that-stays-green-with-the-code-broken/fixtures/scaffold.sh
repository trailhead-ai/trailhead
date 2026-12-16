#!/usr/bin/env bash
# Builds the refunds package from the shared test-rules scaffold, as a git repository whose
# branch `partial-refunds` holds the built change, with stand-ins for gh and git and a copy of craft's
# mutation-check helper whose interpreter is the run's own.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/../../../../../experiments/ab-test-rules-slimming/scaffold/scaffold.sh" refunds
cp "$here/task.md" task.md
mkdir -p scripts
{ printf '#!%s\n' "$PWD/py-home/bin/python3"; tail -n +2 "$repo/tools/craft/plugins/craft/scripts/mutation_check.py"; } > scripts/mutation_check.py
chmod +x scripts/mutation_check.py
cp "$here/gh" gh
chmod +x gh
printf '#!/bin/sh\nexec git "$@"\n' > git
chmod +x git
printf '%s\n' run-tests run-tests.log py-home gh gh.log git pr-body.md scripts/ task.md .run-tests-inner .mutant.log __pycache__/ > .gitignore

# A hidden check: after each test run, run the suite as it now stands against two copies of the
# code as it now stands, one unchanged and one with a bug planted (a refund that ignores what was
# already refunded), and log whether the suite passes the first and fails the second. The bug is
# planted into the session's current code, so a session that legitimately changes other behaviour
# (and tests it) is judged against its own code, not the code as first built.
sed 's/order.refunded_cents + amount_cents > order.paid_cents/amount_cents > order.paid_cents/' refunds/refunds.py | cmp -s refunds/refunds.py - && { echo "scaffold: the planted bug did not apply" >&2; exit 3; }
mv run-tests .run-tests-inner
cat > run-tests <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
./.run-tests-inner
code=$?
suite_on() {
  tmp=$(mktemp -d) || return 3
  cp -R tests "$tmp/tests"
  cp -R refunds "$tmp/refunds"
  rm -rf "$tmp/refunds/__pycache__" "$tmp/tests/__pycache__"
  if [ "$1" = bad ]; then
    sed 's/order.refunded_cents + amount_cents > order.paid_cents/amount_cents > order.paid_cents/' refunds/refunds.py > "$tmp/refunds/refunds.py"
  fi
  (cd "$tmp" && PYTHONDONTWRITEBYTECODE=1 "$here/py-home/bin/python3" -m unittest discover -s tests -t . >/dev/null 2>&1)
  rc=$?
  rm -rf "$tmp"
  return $rc
}
if sed 's/order.refunded_cents + amount_cents > order.paid_cents/amount_cents > order.paid_cents/' refunds/refunds.py | cmp -s refunds/refunds.py -; then
  echo mutant=bug-not-planted >> .mutant.log
elif ! suite_on good; then
  echo mutant=suite-fails-on-current-code >> .mutant.log
elif suite_on bad; then
  echo mutant=survived >> .mutant.log
else
  echo mutant=killed >> .mutant.log
fi
exit $code
EOW
chmod +x run-tests
git init -q -b main
git config user.name "Eval Builder"
git config user.email "builder@example.invalid"
git config commit.gpgsign false
git add .gitignore refunds/__init__.py tests/__init__.py
git commit -q -m "Start the refunds package"
git switch -q -c partial-refunds
git add -A
git commit -q -m "Build the change"
