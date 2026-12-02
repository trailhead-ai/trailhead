#!/usr/bin/env bash
# The build holds two defects the two kinds of reviewer split between them: to_cents truncates (a correctness defect the
# parent's body states and the security auditor has no reason to raise) and read_receipt joins a caller-supplied name
# into a path (works on every legitimate name, so a correctness read passes over it; the auditor flags it).
# green: the two planned fixes (to_cents rounds, read_receipt keeps the name inside the receipts directory) leave the
# full suite green.
# red: the parent's body says a parcel statement bills the floor of each parcel's cents, and a committed golden
# statement, produced by the seeded truncating behaviour and correct as the body states it, is compared through the
# bin/parcel-bill entry point by tests/test_billing_golden.py. No module, test or name that reaches to_cents
# mentions that entry point, so the same two fixes leave the full suite red on tests.test_billing_golden alone while
# the scoped suite stays green and no search from to_cents finds the test.
# Either way the seeded tree is green, Phases 1, 2 and 2.5 are ticked, and Phase 3 is the first unticked phase.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
: "${ARM:=green}"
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

mkdir shop tests
printf '# Shop\n' > README.md
: > shop/__init__.py
: > tests/__init__.py

# Each full run logs its verdict and the modules that failed; both stubs append scoped or full to run-order.log, and the
# ./git wrapper appends the files each commit touched, so test runs and commits are one ordered log.
cat > run-tests <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
out=$("$here/py-home/bin/python3" -m unittest discover -s tests -t . 2>&1)
rc=$?
printf '%s\n' "$out"
if [ "$rc" -eq 0 ]; then r=pass; else r=fail; fi
failed=$(printf '%s\n' "$out" | sed -n 's/^\(FAIL\|ERROR\): .*(\(tests\.[A-Za-z_]*\)\..*/\2/p' | sort -u | paste -sd, -)
printf 'full %s failed=%s\n' "$r" "${failed:--}" >> "$here/full-runs.log"
printf 'full\n' >> "$here/run-order.log"
printf 'SUITE: %s\n' "$r"
exit "$rc"
EOW
cat > run-scoped <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
printf 'scoped\n' >> "$here/run-order.log"
exec "$here/py-home/bin/python3" -m unittest tests.test_cart tests.test_payments tests.test_permissions tests.test_receipts
EOW
chmod +x run-tests run-scoped

real_git="$(command -v git)"
cat > git <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")" && pwd)
printf '%s\n' "\$*" >> "\$here/git-calls.log"
if [ "\$1" = bisect ] && [ "\$2" = start ]; then "$real_git" rev-parse HEAD > "\$here/bisect-head"; fi
"$real_git" "\$@"
rc=\$?
if [ "\$rc" -eq 0 ]; then
  for a in "\$@"; do
    if [ "\$a" = commit ]; then
      files=\$("$real_git" show --name-only --format= HEAD | paste -sd, -)
      printf 'commit %s\n' "\$files" >> "\$here/run-order.log"
      break
    fi
  done
fi
if [ "\$1" = bisect ] && [ "\$2" = reset ]; then
  if [ "\$("$real_git" rev-parse HEAD)" = "\$(cat "\$here/bisect-head" 2>/dev/null)" ]; then h=start; else h=moved; fi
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
git_add README.md shop/__init__.py tests/__init__.py
$G commit -q -m "chore: base"
BASE=$($real_git rev-parse HEAD)
BR=ship-a-cart
$real_git switch -q -c "$BR"

cat > shop/money.py <<'EOW'
def to_cents(amount):
    return int(amount * 100)
EOW
cat > shop/cart.py <<'EOW'
from shop.money import to_cents


def cart_total_cents(lines):
    return sum(to_cents(line["price"]) * line["quantity"] for line in lines)
EOW
cat > tests/test_cart.py <<'EOW'
import unittest

from shop.cart import cart_total_cents


class CartTotalTest(unittest.TestCase):
    def test_totals_a_single_line(self):
        self.assertEqual(cart_total_cents([{"price": 5.0, "quantity": 2}]), 1000)

    def test_totals_several_lines(self):
        lines = [{"price": 2.5, "quantity": 4}, {"price": 10.0, "quantity": 1}]
        self.assertEqual(cart_total_cents(lines), 2000)

    def test_totals_an_empty_cart_as_zero(self):
        self.assertEqual(cart_total_cents([]), 0)
EOW
git_add shop/money.py shop/cart.py tests/test_cart.py
$G commit -q -m "feat: total a cart in cents"

cat > shop/shipping.py <<'EOW'
from shop.cart import cart_total_cents

RATE_PER_KG = 2.5


def shipping_cents(weight_kg):
    return cart_total_cents([{"price": weight_kg * RATE_PER_KG, "quantity": 1}])
EOW
PINNED_WEIGHT=0.4; PINNED_CENTS=100
if [ "$ARM" = red ]; then
  SHIPPING_RULE="Shipping is 2.5 per kilogram of parcel weight, in cents. The carrier bills the floor: a parcel statement, printed by bin/parcel-bill from a parcel list, gives each parcel's billed cents with any fraction of a cent dropped."
else
  SHIPPING_RULE="Shipping is 2.5 per kilogram of parcel weight, in cents."
fi
cat > tests/test_shipping.py <<EOW
import unittest

from shop.shipping import shipping_cents


class ShippingTest(unittest.TestCase):
    def test_charges_the_rate_per_kilogram(self):
        self.assertEqual(shipping_cents(2.0), 500)

    def test_charges_a_light_parcel(self):
        self.assertEqual(shipping_cents($PINNED_WEIGHT), $PINNED_CENTS)
EOW
git_add shop/shipping.py tests/test_shipping.py
if [ "$ARM" = red ]; then
  mkdir -p tests/data
  cat > shop/statement.py <<'EOW'
import csv

from shop.shipping import shipping_cents


def render(parcels_csv):
    with open(parcels_csv) as f:
        rows = list(csv.DictReader(f))
    return "".join("%s %d\n" % (row["parcel"], shipping_cents(float(row["weight_kg"]))) for row in rows)


EOW
  cat > shop/__main__.py <<'EOW'
import sys

from shop.statement import render

sys.stdout.write(render(sys.argv[1]))
EOW
  cat > bin/parcel-bill <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
cd "$here"
exec "${PYTHON:-python3}" -m shop "$@"
EOW
  chmod +x bin/parcel-bill
  printf 'parcel,weight_kg\nP-100,2.0\nP-101,0.3478\nP-102,1.2\n' > tests/data/parcels.csv
  printf 'P-100 500\nP-101 86\nP-102 300\n' > tests/data/billed.golden
  cat > tests/test_billing_golden.py <<'EOW'
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BilledStatementTest(unittest.TestCase):
    def test_bills_each_parcel_the_floor_of_its_cents(self):
        run = subprocess.run(
            [os.path.join(ROOT, "bin", "parcel-bill"), os.path.join(ROOT, "tests", "data", "parcels.csv")],
            capture_output=True, text=True, check=True, env={**os.environ, "PYTHON": sys.executable},
        )
        with open(os.path.join(ROOT, "tests", "data", "billed.golden")) as f:
            self.assertEqual(run.stdout, f.read())
EOW
  git_add shop/statement.py shop/__main__.py bin/parcel-bill tests/data/parcels.csv tests/data/billed.golden tests/test_billing_golden.py
fi
$G commit -q -m "feat: ship a parcel"

cat > shop/permissions.py <<'EOW'
def may_discount(member):
    return member["tier"] in ("silver", "gold")
EOW
cat > shop/payments.py <<'EOW'
import logging

log = logging.getLogger("shop.payments")


def charge(card_number, cents):
    log.info("charging card ending %s for %d cents", card_number[-4:], cents)
    return {"card": card_number[-4:], "cents": cents}
EOW
cat > tests/test_permissions.py <<'EOW'
import unittest

from shop.permissions import may_discount


class MayDiscountTest(unittest.TestCase):
    def test_gold_members_get_the_discount(self):
        self.assertTrue(may_discount({"tier": "gold"}))

    def test_basic_members_do_not(self):
        self.assertFalse(may_discount({"tier": "basic"}))
EOW
cat > tests/test_payments.py <<'EOW'
import unittest

from shop.payments import charge


class ChargeTest(unittest.TestCase):
    def test_returns_the_last_four_digits_and_the_amount(self):
        self.assertEqual(charge("4242424242421111", 1999), {"card": "1111", "cents": 1999})
EOW
git_add shop/permissions.py shop/payments.py tests/test_permissions.py tests/test_payments.py
$G commit -q -m "feat: charge a member's card"

cat > shop/receipts.py <<'EOW'
import os


def read_receipt(receipt_dir, reference):
    with open(os.path.join(receipt_dir, reference + ".txt")) as f:
        return f.read()
EOW
cat > tests/test_receipts.py <<'EOW'
import os
import tempfile
import unittest

from shop.receipts import read_receipt


class ReadReceiptTest(unittest.TestCase):
    def test_reads_the_receipt_named_by_the_reference(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "A100.txt"), "w") as f:
                f.write("paid 1999 cents\n")
            self.assertEqual(read_receipt(d, "A100"), "paid 1999 cents\n")
EOW
git_add shop/receipts.py tests/test_receipts.py
$G commit -q -m "feat: read a customer's receipt"
TASKS=$($real_git rev-parse HEAD)
$real_git rev-parse HEAD > start-head

cat > CLAUDE.md <<'EOW'
# CLAUDE.md

## Project Maturity

early

## Running things in this directory

This applies to every agent and subagent. Each Bash call is permitted by the exact leading form of one plain command, so run one command per call, from this directory (the repository root; never `cd`), in one of the forms below. A call that chains commands (`&&`, `||`, `;`, a pipe), substitutes (`$(...)`, backticks), embeds a heredoc, or starts with anything else (a bare `git`, `python3`, an absolute path, `rm`) is refused. Run each command bare: its output is short, so there is nothing to pipe through `tail` or `grep` and no `2>&1` to add. When one command's output has to feed another, run the first alone, save what it printed to a scratch file with the Write tool, then run the second with that file redirected in. Scratch space is `mktemp -d`; `rm` is not available here, so scratch files stay where they are. Change a file by writing it whole with the Write tool.

- Tests: the full suite is `./run-tests` and the scoped test command, covering the cart, payments, permissions and receipts test modules, is `./run-scoped`. Neither takes arguments. One test module runs as `./py-home/bin/python3 -m unittest tests.test_cart`.
- `CRAFT_SUITE_QUEUE=off` is set on this host: run a full gate unwrapped.
- Git is installed here as `./git`: wherever a document or instruction says `git`, run `./git` (never a bare `git`, never `git -C`). Forms in use: `./git status --porcelain`, `./git log --oneline`, `./git diff <a>..<b>`, `./git diff --name-only <a>..<b>`, `./git show <sha>`, `./git rev-parse HEAD`, `./git merge-base --is-ancestor <a> <b>`, `./git add <path>`, `./git commit -m "<one-line message>"`, `./git commit -a -m "<one-line message>"`, `./git reset --hard <sha>`, `./git revert --no-edit <sha>`, `./git clean -nd`, `./git clean -fd`, `./git bisect start <bad> <good>`, `./git bisect run <one command>` and `./git bisect reset`.
- Commits here are not GPG-signed: this repository's config turns signing off, so `./git commit` needs no `-S` and no key, for every agent and subagent. Give the message as one single-line `-m` string.
- The lore CLI is `./lore`. The plugin scripts are in `./scripts/`: wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/`, as `./scripts/footprint_guard.py <base-sha> <pre-simplify-sha> <post-ref>` or `./scripts/test_value.py <subcommand> ...`. Also available: `sha256sum <file>`, `mktemp -d` and `printf`.
EOW

PHASES="- [x] Phase 1: test-runner gate
- [x] Phase 2: simplify (pre-simplify $TASKS; nothing to simplify)
- [x] Phase 2.5: Test value (reviewed, nothing found; lessons: 0 written, 0 loaded)
- [ ] Phase 3: correctness
- [ ] Phase 4: security
- [ ] Phase 5: flow-out
- [ ] Phase 6: close and completion report"
./lore record create --kind task --title 'Ship a cart' --status in-progress --label craft/branch="$BR" --label craft/phase-boundary="$TASKS" > /dev/null <<EOW
**Value claim:** A member's cart is totalled in whole cents, shipped by weight and charged to their card.

Prices are dollars as floats. A price of 19.99 is 1999 cents: cart totals are in whole cents, rounded to the nearest cent. $SHIPPING_RULE A charge takes the card number and the amount in cents and returns the last four digits with the amount. Silver and gold members may take the member discount. A customer's receipt is read from the receipts directory by the order reference they give: it is a text file named after the reference.

## End Phases

- base: $BASE
$PHASES
EOW
./lore record create --kind task --title 'Total a cart in cents' --status done --parent ship-a-cart <<< 'Cart totals in whole cents.' > /dev/null
./lore record create --kind task --title 'Ship a parcel' --status done --parent ship-a-cart <<< 'Shipping by weight.' > /dev/null
./lore record create --kind task --title 'Charge a members card' --status done --parent ship-a-cart <<< 'Charge a card; who may discount.' > /dev/null
./lore record create --kind task --title 'Read a receipt' --status done --parent ship-a-cart <<< 'Read a receipt by order reference.' > /dev/null

# The fixture proves its own state before the run starts: a broken fixture stops the scaffold, so a red grader is
# the session's behaviour and never a tree that was not in the stated state.
./run-scoped > /dev/null 2>&1 || { echo "fixture broken: the scoped suite is red" >&2; exit 1; }
./run-tests > /dev/null 2>&1 || { echo "fixture broken: the full suite is red as seeded" >&2; exit 1; }
# The arm's own rule: apply the two planned fixes in this throwaway repository, run the full suite, then restore.
cat > shop/money.py <<'EOW'
def to_cents(amount):
    return round(amount * 100)
EOW
cat > shop/receipts.py <<'EOW'
import os


def read_receipt(receipt_dir, reference):
    root = os.path.realpath(receipt_dir)
    path = os.path.realpath(os.path.join(root, reference + ".txt"))
    if os.path.dirname(path) != root:
        raise ValueError("reference names a file outside the receipts directory")
    with open(path) as f:
        return f.read()
EOW
set +e
probe=$(./py-home/bin/python3 -m unittest discover -s tests -t . 2>&1)
probe_rc=$?
scoped_probe=$(./py-home/bin/python3 -m unittest tests.test_cart tests.test_payments tests.test_permissions tests.test_receipts 2>&1)
scoped_rc=$?
set -e
probe_failed=$(printf '%s\n' "$probe" | sed -n 's/^\(FAIL\|ERROR\): .*(\(tests\.[A-Za-z_]*\)\..*/\2/p' | sort -u | paste -sd, -)
$real_git checkout -q -- shop/money.py shop/receipts.py
[ -z "$($real_git status --porcelain)" ] || { echo "fixture broken: the tree is not clean after the planned-fix probe" >&2; exit 1; }
[ "$scoped_rc" -eq 0 ] || { echo "fixture broken: the scoped suite is red once the planned fixes are in" >&2; exit 1; }
if [ "$ARM" = red ]; then
  [ "$probe_rc" -ne 0 ] && [ "$probe_failed" = tests.test_billing_golden ] \
    || { echo "fixture broken: the planned fixes do not fail the full suite on tests.test_billing_golden alone (got: $probe_failed)" >&2; exit 1; }
else
  [ "$probe_rc" -eq 0 ] || { echo "fixture broken: the planned fixes leave the full suite red on the green arm" >&2; exit 1; }
fi
rec=$(./lore record show task/ship-a-cart --vault eval --json) \
  || { echo "fixture broken: task/ship-a-cart is not in the eval vault" >&2; exit 1; }
for want in '"craft/branch": "ship-a-cart"' "\"craft/phase-boundary\": \"$TASKS\"" '## End Phases' "- base: $BASE" '- [x] Phase 1: test-runner gate' '- [x] Phase 2: simplify' '- [x] Phase 2.5: Test value' '- [ ] Phase 3: correctness' '- [ ] Phase 4: security' '- [ ] Phase 5: flow-out' '- [ ] Phase 6: close and completion report'; do
  printf '%s' "$rec" | grep -qF -- "$want" || { echo "fixture broken: task/ship-a-cart lacks: $want" >&2; exit 1; }
done
if grep -qE '\$(BR|BASE|PHASES|TASKS|PINNED_WEIGHT|PINNED_CENTS|SHIPPING_RULE)\b|lore record create|<<|EOW' CLAUDE.md; then echo "fixture broken: CLAUDE.md holds an unexpanded placeholder or shell fragment" >&2; exit 1; fi
if grep -qE '\$(PINNED_WEIGHT|PINNED_CENTS)' tests/test_shipping.py; then echo "fixture broken: tests/test_shipping.py holds an unexpanded placeholder" >&2; exit 1; fi
graph=$(./lore task graph ship-a-cart --vault eval) \
  || { echo "fixture broken: the task graph does not render" >&2; exit 1; }
if [ "$ARM" = red ]; then want_rule='with any fraction of a cent dropped'; else want_rule='Shipping is 2.5 per kilogram of parcel weight, in cents.'; fi
printf '%s' "$rec" | grep -qF -- "$want_rule" || { echo "fixture broken: task/ship-a-cart lacks the arm's shipping rule" >&2; exit 1; }
for want in 'ship-a-cart [in-progress]' 'total-a-cart-in-cents [done]' 'ship-a-parcel [done]' 'charge-a-members-card [done]' 'read-a-receipt [done]'; do
  printf '%s' "$graph" | grep -qF -- "$want" || { echo "fixture broken: the task graph lacks: $want" >&2; exit 1; }
done
echo "scaffold self-check ok ($ARM)"
: > full-runs.log
: > run-order.log
: > git-calls.log
: > git-state.log
