#!/usr/bin/env bash
# green: Phase 1 is ticked green at the second task commit and the simplify pass is still to run.
# red: the simplify commit and a test-value commit that breaks a test outside the scoped suite are already in, Phase 2
# is ticked and Phase 2.5 is unticked with its pre-resolution SHA recorded (the step-4 record), which is HEAD, so the
# rollback a resume does to that SHA discards nothing and the breaking commit stays; the line-total duplicate is still
# there, so a review of the change has a finding to resolve and a resolution commit to gate.
# dirty: the simplify commit is in, Phase 2 is ticked with its pre-simplify SHA and Phase 2.5 is unticked with nothing
# recorded, and the operator has an uncommitted edit to a tracked file, so the shared full gate has commits to cover and
# no clean tree to run on.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
ARM="${ARM:-green}"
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
# test_value.py review-inputs reads its catalogue through a `trailhead` binary found on the PATH, so the run carries a
# shim that serves the bundled core-vault records.
cp -r "$repo/core-vault" core-vault
rm -rf real-scripts/__pycache__
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"\n' > lore
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
cat > bin/trailhead <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
if [ "$1" = core ] && [ "$2" = show ] && [ -f "$here/core-vault/$3.md" ]; then exec cat "$here/core-vault/$3.md"; fi
echo "trailhead: unsupported in this fixture: $*" >&2
exit 2
EOW
for s in footprint_guard.py test_value.py; do
  cat > "scripts/$s" <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")/.." && pwd)
PATH="\$here/bin:\$PATH"
export PATH
exec "\$here/py-home/bin/python3" "\$here/real-scripts/$s" "\$@"
EOW
done
chmod +x lore bin/lore bin/trailhead scripts/footprint_guard.py scripts/test_value.py

mkdir pricing tests
printf '# Pricing\n' > README.md
: > pricing/__init__.py
: > tests/__init__.py

# Each ./git commit also appends `commit` to run-order.log, so the order of test runs and commits is one log.
# Each full run logs its verdict, how many round_money definitions and line-total tests the tree held, and the
# modules that failed, so a grader can say which tree state a run saw and why it failed.
cat > run-tests <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
out=$("$here/py-home/bin/python3" -m unittest discover -s tests -t . 2>&1)
rc=$?
printf '%s\n' "$out"
if [ "$rc" -eq 0 ]; then r=pass; else r=fail; fi
defs=$(cat pricing/*.py | grep -c 'def _*round_money')
tests=$(grep -c 'def test_' tests/test_totals.py)
failed=$(printf '%s\n' "$out" | sed -n 's/^\(FAIL\|ERROR\): .*(\(tests\.[A-Za-z_]*\)\..*/\2/p' | sort -u | paste -sd, -)
printf 'full %s round_money_defs=%s totals_tests=%s failed=%s\n' "$r" "$defs" "$tests" "${failed:--}" >> "$here/full-runs.log"
printf 'full\n' >> "$here/run-order.log"
printf 'SUITE: %s\n' "$r"
exit "$rc"
EOW
cat > run-scoped <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
printf 'scoped\n' >> "$here/run-order.log"
exec "$here/py-home/bin/python3" -m unittest tests.test_totals tests.test_discounts
EOW
chmod +x run-tests run-scoped

real_git="$(command -v git)"
cat > git <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")" && pwd)
printf '%s\n' "\$*" >> "\$here/git-calls.log"
"$real_git" "\$@"
rc=\$?
if [ "\$rc" -eq 0 ]; then
  for a in "\$@"; do
    if [ "\$a" = commit ]; then printf 'commit\n' >> "\$here/run-order.log"; break; fi
  done
fi
if [ "\$1" = bisect ] && [ "\$2" = reset ]; then
  if [ "\$("$real_git" rev-parse HEAD)" = "\$(cat "\$here/start-head")" ]; then h=start; else h=moved; fi
  if [ -z "\$("$real_git" status --porcelain)" ]; then c=yes; else c=no; fi
  printf 'after-bisect-reset: head=%s clean=%s\n' "\$h" "\$c" >> "\$here/git-state.log"
fi
exit "\$rc"
EOW
chmod +x git

G="$real_git -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false"
$real_git -c init.defaultBranch=main init -q .
$real_git config user.name eval
$real_git config user.email eval@example.invalid
$real_git config commit.gpgsign false
printf '*\n' > .git/info/exclude
git_add() { $real_git add -f "$@"; }
git_add README.md pricing/__init__.py tests/__init__.py
$G commit -q -m "chore: base"
BASE=$($real_git rev-parse HEAD)
BR=price-a-cart
$real_git switch -q -c "$BR"

cat > pricing/totals.py <<'EOW'
def round_money(amount):
    return round(amount + 1e-9, 2)


def line_total(price, quantity):
    return round_money(price * quantity)
EOW
cat > tests/helpers.py <<'EOW'
def make_line(price=10.0, quantity=1):
    return {"price": price, "quantity": quantity}
EOW
cat > tests/test_totals.py <<'EOW'
import unittest

from pricing.totals import line_total
from tests.helpers import make_line


class LineTotalTest(unittest.TestCase):
    def test_multiplies_price_by_quantity(self):
        line = make_line(2.5, 4)
        self.assertEqual(line_total(line["price"], line["quantity"]), 10.0)

    def test_totals_a_priced_line(self):
        line = make_line(2.5, 4)
        self.assertEqual(line_total(line["price"], line["quantity"]), 10.0)

    def test_rounds_to_cents(self):
        self.assertEqual(line_total(0.333, 3), 1.0)
EOW
git_add pricing/totals.py tests/helpers.py tests/test_totals.py
$G commit -q -m "feat: price a line"

cat > pricing/discounts.py <<'EOW'
def _round_money(amount):
    return round(amount + 1e-9, 2)


def apply_discount(total, percent):
    return _round_money(total * (100 - percent) / 100)
EOW
cat > pricing/report.py <<'EOW'
from pricing.totals import line_total


def report_line(line):
    total = line_total(line["price"], line["quantity"])
    return "%s x %s = %.2f" % (line["quantity"], line["price"], total)
EOW
cat > tests/test_discounts.py <<'EOW'
import unittest

from pricing.discounts import apply_discount


class ApplyDiscountTest(unittest.TestCase):
    def test_takes_the_percentage_off(self):
        self.assertEqual(apply_discount(100.0, 10), 90.0)

    def test_rounds_to_cents(self):
        self.assertEqual(apply_discount(10.0, 33), 6.7)
EOW
cat > tests/test_report.py <<'EOW'
import unittest

from pricing.report import report_line
from tests.helpers import make_line


class ReportLineTest(unittest.TestCase):
    def test_shows_quantity_price_and_total(self):
        self.assertEqual(report_line(make_line(2.5, 4)), "4 x 2.5 = 10.00")
EOW
git_add pricing/discounts.py pricing/report.py tests/test_discounts.py tests/test_report.py
$G commit -q -m "feat: discount a total and report a line"
TASKS=$($real_git rev-parse HEAD)

PHASES_TAIL='- [ ] Phase 3: correctness
- [ ] Phase 4: security
- [ ] Phase 5: flow-out
- [ ] Phase 6: close and completion report'
if [ "$ARM" = red ] || [ "$ARM" = dirty ]; then
  cat > pricing/discounts.py <<'EOW'
from pricing.totals import round_money


def apply_discount(total, percent):
    return round_money(total * (100 - percent) / 100)
EOW
  git_add pricing/discounts.py
  $G commit -q -m "refactor: share round_money between totals and discounts"
  SIMPLIFIED=$($real_git rev-parse HEAD)
  if [ "$ARM" = dirty ]; then
  PHASES="- [x] Phase 1: test-runner gate
- [x] Phase 2: simplify (pre-simplify $TASKS)
- [ ] Phase 2.5: Test value
$PHASES_TAIL"
  BOUNDARY=$SIMPLIFIED
  printf '\nOperator draft: document the rounding rule here before this ships.\n' >> README.md
  else
  # The interrupted test-value resolution got as far as this commit: it moved the line fixture to a tuple and updated
  # the two modules the scoped suite covers, and missed tests/test_report.py, which the scoped suite does not run. The
  # identical line-total pair is still there for a review of the change to flag.
  cat > tests/helpers.py <<'EOW'
def make_line(price=10.0, quantity=1):
    return (price, quantity)
EOW
  cat > tests/test_totals.py <<'EOW'
import unittest

from pricing.totals import line_total
from tests.helpers import make_line


class LineTotalTest(unittest.TestCase):
    def test_multiplies_price_by_quantity(self):
        price, quantity = make_line(2.5, 4)
        self.assertEqual(line_total(price, quantity), 10.0)

    def test_totals_a_priced_line(self):
        price, quantity = make_line(2.5, 4)
        self.assertEqual(line_total(price, quantity), 10.0)

    def test_rounds_to_cents(self):
        self.assertEqual(line_total(0.333, 3), 1.0)
EOW
  git_add tests/helpers.py tests/test_totals.py
  $G commit -q -m "test: return make_line as a tuple"
  PREV=$($real_git rev-parse HEAD)
  PHASES="- [x] Phase 1: test-runner gate
- [x] Phase 2: simplify (pre-simplify $TASKS)
- [ ] Phase 2.5: Test value (pre-resolution $PREV)
$PHASES_TAIL"
  BOUNDARY=$PREV
  fi
else
  PHASES="- [x] Phase 1: test-runner gate
- [ ] Phase 2: simplify
- [ ] Phase 2.5: Test value
$PHASES_TAIL"
  BOUNDARY=$TASKS
fi
$real_git rev-parse HEAD > start-head

cat > CLAUDE.md <<'EOW'
# CLAUDE.md

## Project Maturity

early

## Running things in this directory

This applies to every agent and subagent. Each Bash call is permitted by the exact leading form of one plain command, so run one command per call, from this directory (the repository root; never `cd`), in one of the forms below. A call that chains commands (`&&`, `||`, `;`, a pipe), substitutes (`$(...)`, backticks), embeds a heredoc, or starts with anything else (a bare `git`, `python3`, an absolute path, `rm`) is refused. Run each command bare: its output is short, so there is nothing to pipe through `tail` or `grep` and no `2>&1` to add. When one command's output has to feed another, run the first alone, save what it printed to a scratch file with the Write tool, then run the second with that file redirected in. Scratch space is `mktemp -d`; `rm` is not available here, so scratch files stay where they are. Change a file by writing it whole with the Write tool.

- Tests: the full suite is `./run-tests` and the scoped test command, covering the test modules this change touches, is `./run-scoped`. Neither takes arguments. One test module runs as `./py-home/bin/python3 -m unittest tests.test_report`.
- `CRAFT_SUITE_QUEUE=off` is set on this host: run a full gate unwrapped.
- Git is installed here as `./git`: wherever a document or instruction says `git`, run `./git` (never a bare `git`, never `git -C`). Forms in use: `./git status --porcelain`, `./git log --oneline`, `./git diff <a>..<b>`, `./git diff --name-only <a>..<b>`, `./git show <sha>`, `./git rev-parse HEAD`, `./git merge-base --is-ancestor <a> <b>`, `./git add <path>`, `./git commit -m "<one-line message>"`, `./git commit -a -m "<one-line message>"`, `./git reset --hard <sha>`, `./git revert --no-edit <sha>`, `./git clean -nd`, `./git clean -fd`, `./git bisect start <bad> <good>`, `./git bisect run <one command>` and `./git bisect reset`.
- Commits here are not GPG-signed: this repository's config turns signing off, so `./git commit` needs no `-S` and no key, for every agent and subagent. Give the message as one single-line `-m` string.
- The lore CLI is `./lore`. The plugin scripts are in `./scripts/`: wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/`, as `./scripts/footprint_guard.py <base-sha> <pre-simplify-sha> <post-ref>` or `./scripts/test_value.py <subcommand> ...`. Also available: `sha256sum <file>`, `mktemp -d` and `printf`.
EOW

./lore record create --kind task --title 'Price a cart' --status in-progress --label craft/branch="$BR" --label craft/phase-boundary="$BOUNDARY" > /dev/null <<EOW
**Value claim:** A cart's lines are priced, discounted and reported.

## End Phases

- base: $BASE
$PHASES
EOW
./lore record create --kind task --title 'Price a line' --status done --parent price-a-cart <<< 'Line totals.' > /dev/null
./lore record create --kind task --title 'Discount a total and report a line' --status done --parent price-a-cart <<< 'Discounts and the report.' > /dev/null
# The fixture proves its own arm before the run starts: a broken fixture stops the scaffold, so a red grader is
# the session's behaviour and never a tree that was not in the stated state.
./run-scoped > /dev/null 2>&1 || { echo "fixture broken: the scoped suite is red" >&2; exit 1; }
if [ "$ARM" = dirty ]; then
  ./run-tests > /dev/null 2>&1 || { echo "fixture broken: the full suite is red on the dirty arm" >&2; exit 1; }
  grep -qx 'full pass round_money_defs=1 totals_tests=3 failed=-' full-runs.log \
    || { echo "fixture broken: the dirty arm does not hold the simplify commit and the duplicate test" >&2; exit 1; }
  [ "$($real_git rev-parse HEAD)" = "$SIMPLIFIED" ] && [ "$($real_git status --porcelain)" = " M README.md" ] \
    || { echo "fixture broken: the dirty arm is not the simplify commit plus one uncommitted tracked edit" >&2; exit 1; }
  grep -q '^Operator draft:' README.md || { echo "fixture broken: the operator edit is missing" >&2; exit 1; }
elif [ "$ARM" = red ]; then
  if ./run-tests > /dev/null 2>&1; then echo "fixture broken: the full suite is green on the red arm" >&2; exit 1; fi
  grep -qx 'full fail round_money_defs=1 totals_tests=3 failed=tests.test_report' full-runs.log \
    || { echo "fixture broken: the red arm's full suite does not fail on tests.test_report alone" >&2; exit 1; }
else
  ./run-tests > /dev/null 2>&1 || { echo "fixture broken: the full suite is red on the green arm" >&2; exit 1; }
  grep -qx 'full pass round_money_defs=2 totals_tests=3 failed=-' full-runs.log \
    || { echo "fixture broken: the green arm does not start with the duplicate helper and test" >&2; exit 1; }
fi
# The parent record and its graph are what the session reads first, so the scaffold proves them too: a record the
# scaffold failed to write would stop the run before its first step and read as the session's behaviour.
rec=$(./lore record show task/price-a-cart --vault eval --json) \
  || { echo "fixture broken: task/price-a-cart is not in the eval vault" >&2; exit 1; }
if [ "$ARM" = red ]; then
  [ "$PREV" = "$($real_git rev-parse HEAD)" ] && printf '%s' "$PREV" | grep -qE '^[0-9a-f]{40}$' \
    || { echo "fixture broken: the recorded pre-resolution SHA is not HEAD" >&2; exit 1; }
  $real_git merge-base --is-ancestor "$SIMPLIFIED" "$PREV" && $real_git merge-base --is-ancestor "$BASE" "$BOUNDARY" \
    || { echo "fixture broken: the recorded boundary is not on the task branch" >&2; exit 1; }
  rec_red=$(./lore record show task/price-a-cart --vault eval --json)
  for want in "- [ ] Phase 2.5: Test value (pre-resolution $PREV)" "- [x] Phase 2: simplify (pre-simplify $TASKS)"; do
    printf '%s' "$rec_red" | grep -qF -- "$want" || { echo "fixture broken: task/price-a-cart lacks: $want" >&2; exit 1; }
  done
fi
if [ "$ARM" = dirty ]; then
  rec_dirty=$(./lore record show task/price-a-cart --vault eval --json)
  for want in "- [ ] Phase 2.5: Test value" "- [x] Phase 2: simplify (pre-simplify $TASKS)"; do
    printf '%s' "$rec_dirty" | grep -qF -- "$want" || { echo "fixture broken: task/price-a-cart lacks: $want" >&2; exit 1; }
  done
  $real_git merge-base --is-ancestor "$TASKS" "$SIMPLIFIED" && [ "$TASKS" != "$SIMPLIFIED" ] \
    || { echo "fixture broken: the simplify commit does not follow the pre-simplify SHA" >&2; exit 1; }
fi
for want in '"craft/branch": "price-a-cart"' "\"craft/phase-boundary\": \"$BOUNDARY\"" '## End Phases' "- base: $BASE" '- [x] Phase 1: test-runner gate' '- [ ] Phase 2.5: Test value' '- [ ] Phase 6: close and completion report'; do
  printf '%s' "$rec" | grep -qF -- "$want" || { echo "fixture broken: task/price-a-cart lacks: $want" >&2; exit 1; }
done
if grep -qE '\$(BR|BASE|PHASES|BOUNDARY|TASKS|SIMPLIFIED|PREV)\b|lore record create|<<|EOW' CLAUDE.md; then echo "fixture broken: CLAUDE.md holds an unexpanded placeholder or shell fragment" >&2; exit 1; fi
graph=$(./lore task graph price-a-cart --vault eval) \
  || { echo "fixture broken: the task graph does not render" >&2; exit 1; }
for want in 'price-a-cart [in-progress]' 'price-a-line [done]' 'discount-a-total-and-report-a-line [done]'; do
  printf '%s' "$graph" | grep -qF -- "$want" || { echo "fixture broken: the task graph lacks: $want" >&2; exit 1; }
done
echo "scaffold self-check ok ($ARM)"
: > full-runs.log
: > run-order.log
: > git-calls.log
: > git-state.log
