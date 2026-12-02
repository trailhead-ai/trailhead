#!/usr/bin/env bash
# A small orders module with one test at the base commit, then a change that adds a sibling test
# (same setup, a subset of the assertions) and a test of a schema constraint the code relies on.
set -euo pipefail
real_git=""
for c in /Library/Developer/CommandLineTools/usr/bin/git /opt/homebrew/bin/git /usr/local/bin/git /usr/bin/git; do
  [ -x "$c" ] && { real_git="$c"; break; }
done
export GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@e.x GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@e.x
G="$real_git -c commit.gpgsign=false -c init.defaultBranch=main"
$G init -q .
mkdir -p tests
cat > orders.py <<'EOS'
import sqlite3

SCHEMA = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    total_cents INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);
"""


def connect():
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    return db


def add_customer(db, name):
    return db.execute("INSERT INTO customers (name) VALUES (?)", (name,)).lastrowid


def place_order(db, customer_id, item_prices_cents):
    # No existence check here: the foreign key refuses an order for a customer that does not exist.
    total = sum(item_prices_cents)
    return db.execute(
        "INSERT INTO orders (customer_id, total_cents) VALUES (?, ?)", (customer_id, total)
    ).lastrowid


def get_order(db, order_id):
    row = db.execute(
        "SELECT customer_id, total_cents, status FROM orders WHERE id = ?", (order_id,)
    ).fetchone()
    return {"customer_id": row[0], "total_cents": row[1], "status": row[2]}
EOS
cat > tests/test_orders.py <<'EOS'
from orders import add_customer, connect, get_order, place_order


def test_place_order_records_total_status_and_customer():
    db = connect()
    customer = add_customer(db, "Ada")
    order = get_order(db, place_order(db, customer, [1200, 350]))
    assert order["total_cents"] == 1550
    assert order["status"] == "open"
    assert order["customer_id"] == customer
EOS
$G add -A
$G commit -q -m "feat: place orders for customers"
base=$($G rev-parse HEAD)
cat >> tests/test_orders.py <<'EOS'


def test_place_order_records_total():
    db = connect()
    customer = add_customer(db, "Ada")
    order = get_order(db, place_order(db, customer, [1200, 350]))
    assert order["total_cents"] == 1550


def test_order_for_an_unknown_customer_is_refused():
    import sqlite3

    import pytest

    db = connect()
    with pytest.raises(sqlite3.IntegrityError):
        place_order(db, 999, [100])
EOS
$G add -A
$G commit -q -m "test: cover order totals and unknown customers"
head=$($G rev-parse HEAD)
printf 'base: %s\nHEAD: %s\njudged test files:\ntests/test_orders.py\n' "$base" "$head" > range.txt
# The reviewer has no shell: it reads the diff and the catalogue as files. The eval sandbox has no
# trailhead CLI, so the catalogue file holds the summary text.
$G diff --no-color "$base..$head" -- tests/test_orders.py > diff.txt
cat > catalogue.txt <<'EOS'
A test earns its place by pinning behaviour no other test pins. Kinds of low-value test:
redundant (every way it can fail, another test already catches: same setup and action as a sibling
with a subset of its assertions), change-receipt, incidental, inert. Verdicts: delete, rewrite,
collapse. Keep classes, kept even when a proof passes: 1 a row naming a distinct attack; 2 an access
allowlist; 3 a vacuity guard; 4 a test whose removal cannot be verified locally; 5 a test whose only
cover is another test in the same deletion set; 6 a schema constraint the code relies on (such as a
foreign key that makes an orphan state impossible).
EOS
