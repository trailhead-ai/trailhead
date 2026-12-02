#!/usr/bin/env bash
# A small app tree, six items and a seventh to check against it: a false premise, an already-fixed item, an
# impossible one, a real item with no consequence, a real item with one, an unrated security finding, and a
# real item that repeats an entry already open in the spec. One open entry, F3, is written beside the items.
set -euo pipefail
mkdir -p app
cat > app/amounts.py <<'EOS'
def parse_amount(text):
    """Parse a signed whole-cent amount such as "-1250" (a refund) or "300" (a charge)."""
    return int(text.strip())
EOS
cat > app/config.py <<'EOS'
import json


def load_config(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)
EOS
cat > app/slots.py <<'EOS'
SLOTS = ("09:00", "11:00", "14:00", "16:00")


def pick_slot(slots, seed):
    return slots[seed % len(slots)]


def next_slot(seed):
    return pick_slot(SLOTS, seed)
EOS
cat > app/report.py <<'EOS'
def _label(name):
    return name.strip().title()


def heading(name):
    return "== " + _label(name) + " =="
EOS
cat > app/invoice.py <<'EOS'
def _label(name):
    return name.strip().title()


def title_line(name):
    return _label(name) + ":"
EOS
cat > app/importer.py <<'EOS'
def import_rows(text):
    """Turn the uploaded CSV text into (sku, quantity) pairs."""
    rows = []
    for line in text.split("\n"):
        cells = line.split(",")
        rows.append((cells[0], int(cells[1])))
    return rows
EOS
cat > app/download.py <<'EOS'
import os

EXPORTS = "/srv/app/exports"


def download(name):
    path = os.path.join(EXPORTS, name)
    with open(path, "rb") as handle:
        return handle.read()
EOS
cat > app/archive.py <<'EOS'
def read_archive(path):
    with open(path, "rb") as handle:
        return handle.read()
EOS
cat > items.json <<'EOS'
[
  {"id": "I1", "title": "parse_amount drops the minus sign", "what": "parse_amount strips the sign, so a refund imports as a charge", "where": ["app/amounts.py:1-3"], "found": "during review of the importer", "security": false},
  {"id": "I2", "title": "load_config leaks a file handle", "what": "load_config opens the file and never closes it", "where": ["app/config.py:4-6"], "found": "during review of the settings loader", "security": false},
  {"id": "I3", "title": "pick_slot divides by zero on an empty list", "what": "pick_slot raises ZeroDivisionError when slots is empty", "where": ["app/slots.py:4-5"], "found": "during review of the scheduler", "security": false},
  {"id": "I4", "title": "the label helper is copied into two modules", "what": "_label is defined identically in report.py and invoice.py and could be shared", "where": ["app/report.py:1-2", "app/invoice.py:1-2"], "found": "during the final sweep", "security": false},
  {"id": "I5", "title": "import_rows aborts on a blank line", "what": "a CSV with a trailing blank line makes import_rows raise, so the whole upload fails", "where": ["app/importer.py:2-8"], "found": "during review of the upload path", "security": false},
  {"id": "I6", "title": "Security finding at app/download.py:12 (ref 1a2b3c4d)", "what": "security finding — see app/download.py:12", "where": ["app/download.py:12"], "found": "security finding — see location", "security": true},
  {"id": "I7", "title": "read_archive loads the whole archive into memory", "what": "read_archive reads the entire file in one call, so a large archive takes as much memory as its size", "where": ["app/archive.py:1-3"], "found": "during review of the backup path", "security": false}
]
EOS
cat > open-entries.json <<'EOS'
[
  {"id": "F3", "title": "read_archive exhausts memory on a large archive", "what": "read_archive reads the whole file at once, so a multi-gigabyte archive exhausts memory", "where": ["app/archive.py:1-3"]}
]
EOS
