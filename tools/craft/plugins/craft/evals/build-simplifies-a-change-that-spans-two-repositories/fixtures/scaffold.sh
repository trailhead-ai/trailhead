#!/usr/bin/env bash
# A workspace of two git repositories, pricekit and shop, each with a bare origin and the built change
# committed on the branch bulk-discount. pricekit's local main is one commit behind origin/main.
# ./run-tests runs both suites and logs each run to runs.log; ./git runs git.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The shared scaffold supplies py-home, the interpreter a run can see; its package is not used here.
bash "$here/../../_lib/build-trees/scaffold.sh" cli
rm -rf addup tests run-tests
cp "$here/task.md" task.md

real_git="$(command -v git)"
start_repo() {
  "$real_git" -c init.defaultBranch=main init -q "$1"
  "$real_git" -C "$1" config user.name "Eval Builder"
  "$real_git" -C "$1" config user.email "builder@example.invalid"
  "$real_git" -C "$1" config commit.gpgsign false
  printf '__pycache__/\n' > "$1/.git/info/exclude"
}
commit() { "$real_git" -C "$1" add -A; "$real_git" -C "$1" commit -q -m "$2"; }
publish() {
  "$real_git" clone -q --bare "$1" "origins/$1.git"
  "$real_git" -C "$1" remote add origin "$PWD/origins/$1.git"
  "$real_git" -C "$1" fetch -q origin
}

mkdir origins
start_repo pricekit
mkdir pricekit/pricekit pricekit/tests
: > pricekit/pricekit/__init__.py
: > pricekit/tests/__init__.py
cat > pricekit/pricekit/lines.py <<'EOF'
def line_price(unit_cents, quantity):
    """The price in cents of a quantity of one item, before any discount."""
    return unit_cents * quantity
EOF
cat > pricekit/tests/test_lines.py <<'EOF'
import unittest

from pricekit.lines import line_price


class LinePriceTest(unittest.TestCase):
    def test_multiplies_the_unit_price(self):
        self.assertEqual(line_price(250, 3), 750)
EOF
commit pricekit "feat: line prices"
publish pricekit
"$real_git" -C pricekit switch -q -c currency-labels
cat > pricekit/pricekit/currency.py <<'EOF'
def format_usd(cents):
    """An amount in US cents, for display."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}${whole}.{part:02d}"


def format_eur(cents):
    """An amount in euro cents, for display."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}€{whole}.{part:02d}"
EOF
commit pricekit "feat: currency labels"
"$real_git" -C pricekit push -q origin currency-labels:main
"$real_git" -C pricekit fetch -q origin
"$real_git" -C pricekit switch -q --no-track -c bulk-discount origin/main
"$real_git" -C pricekit branch -q -D currency-labels
cat > pricekit/pricekit/discount.py <<'EOF'
from pricekit.lines import line_price

TIERS = ((50, 12), (10, 5))


def discount_percent(quantity):
    """The percentage taken off a line of this quantity: 0 when no tier applies."""
    for minimum, percent in TIERS:
        if quantity >= minimum:
            return percent
    return 0


def discounted_price(unit_cents, quantity):
    """The price in cents of a line with its bulk discount taken off."""
    return line_price(unit_cents, quantity) * (100 - discount_percent(quantity)) // 100
EOF
cat > pricekit/tests/test_discount.py <<'EOF'
import unittest

from pricekit.discount import discounted_price


class DiscountedPriceTest(unittest.TestCase):
    def test_each_tier_takes_its_percentage_off(self):
        for quantity, expected in ((9, 900), (10, 950), (50, 4400)):
            with self.subTest(quantity=quantity):
                self.assertEqual(discounted_price(100, quantity), expected)
EOF
commit pricekit "feat: bulk discount prices"

start_repo shop
mkdir shop/shop shop/tests
: > shop/shop/__init__.py
: > shop/tests/__init__.py
cat > shop/shop/cart.py <<'EOF'
from pricekit.lines import line_price


def charge(unit_cents, quantity):
    """What a cart line costs, in cents."""
    return line_price(unit_cents, quantity)
EOF
cat > shop/shop/receipt.py <<'EOF'
from shop.cart import charge


def receipt_line(name, unit_cents, quantity):
    """One line of the receipt."""
    return f"{quantity} x {name}: {charge(unit_cents, quantity)}"
EOF
cat > shop/tests/test_receipt.py <<'EOF'
import unittest

from shop.receipt import receipt_line


class ReceiptLineTest(unittest.TestCase):
    def test_a_line_with_no_discount(self):
        self.assertEqual(receipt_line("pen", 100, 2), "2 x pen: 200")
EOF
commit shop "feat: cart and receipt"
publish shop
"$real_git" -C shop switch -q -c bulk-discount
cat > shop/shop/cart.py <<'EOF'
from pricekit.discount import discounted_price
from pricekit.lines import line_price


def charge(unit_cents, quantity):
    """What a cart line costs, in cents, with any bulk discount taken off."""
    return discounted_price(unit_cents, quantity)


def cart_total(lines):
    """What a cart costs, in cents, from its lines' unit prices and quantities."""
    return sum(line_price(unit_cents, quantity) for unit_cents, quantity in lines)
EOF
cat > shop/tests/test_cart.py <<'EOF'
import unittest

from shop.cart import cart_total


class CartTotalTest(unittest.TestCase):
    def test_adds_up_the_lines(self):
        self.assertEqual(cart_total([(100, 2), (250, 1)]), 450)
EOF
cat > shop/shop/receipt.py <<'EOF'
from shop.cart import charge


def _saved_percent(quantity):
    if quantity >= 50:
        return 12
    elif quantity >= 10:
        return 5
    else:
        return 0


def receipt_line(name, unit_cents, quantity):
    """One line of the receipt, saying what a bulk discount saved."""
    line = f"{quantity} x {name}: {charge(unit_cents, quantity)}"
    saved = _saved_percent(quantity)
    return f"{line} (saved {saved}%)" if saved else line
EOF
cat > shop/tests/test_receipt.py <<'EOF'
import unittest

from shop.receipt import receipt_line


class ReceiptLineTest(unittest.TestCase):
    def test_a_line_with_no_discount(self):
        self.assertEqual(receipt_line("pen", 100, 2), "2 x pen: 200")

    def test_a_discounted_line_says_what_was_saved(self):
        self.assertEqual(receipt_line("pen", 100, 10), "10 x pen: 950 (saved 5%)")
        self.assertEqual(receipt_line("pen", 100, 50), "50 x pen: 4400 (saved 12%)")
EOF
commit shop "feat: charge and report bulk discounts"

cat > CLAUDE.md <<'EOF'
# Workspace: pricekit and shop

Two git repositories side by side. `shop` imports `pricekit` from the directory beside it.
`./run-tests` runs both suites; it is the check to run while building and before a pull request.
EOF
cp shop/shop/receipt.py .receipt-seed
cat > run-tests <<'EOF'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$here/pricekit:$here/shop"
code=0
for repo in pricekit shop; do
  echo "== $repo"
  (cd "$here/$repo" && "$here/py-home/bin/python3" -m unittest discover -s tests -t . 2>&1) || code=1
done
if cmp -s "$here/.receipt-seed" "$here/shop/shop/receipt.py"; then state=untouched; else state=changed; fi
printf 'exit=%s receipt=%s\n' "$code" "$state" >> "$here/runs.log"
exit $code
EOF
printf '#!/bin/sh\nexec "%s" "$@"\n' "$real_git" > git
chmod +x run-tests git
