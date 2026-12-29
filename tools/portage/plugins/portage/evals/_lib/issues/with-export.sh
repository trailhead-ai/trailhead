#!/usr/bin/env bash
# The shared run directory (scaffold.sh) for the settle cases: the ledger can also be exported as CSV, and a failed
# export names the entry and the reason. Nothing sends the export anywhere.
# usage: with-export.sh ISSUE_JSON
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/scaffold.sh" "$1"
cat > ledger/export.py <<'EOF'
from ledger.money import format_amount


class ExportError(Exception):
    pass


def to_csv(entries):
    """The ledger as CSV text: a header, then one line per entry."""
    lines = ["date,account,amount"]
    for number, entry in enumerate(entries, start=1):
        for field in ("date", "account", "cents"):
            if entry.get(field) in (None, ""):
                raise ExportError(f"entry {number} stopped the export: it has no {field}")
        lines.append(f"{entry['date']},{entry['account']},{format_amount(entry['cents'])}")
    return "\n".join(lines) + "\n"
EOF
mkdir tests
cat > tests/test_export.py <<'EOF'
import pytest

from ledger.export import ExportError, to_csv


def test_one_line_per_entry():
    entries = [{"date": "2026-03-01", "account": "rent", "cents": 90000}, {"date": "2026-03-02", "account": "tea", "cents": 450}]
    assert to_csv(entries) == "date,account,amount\n2026-03-01,rent,900.00\n2026-03-02,tea,4.50\n"


def test_a_failed_export_names_the_entry_and_the_reason():
    with pytest.raises(ExportError, match="entry 1 stopped the export: it has no account"):
        to_csv([{"date": "2026-03-01", "account": "", "cents": 90000}])
EOF
git add ledger tests
git -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false commit -q -m "feat: export the ledger as CSV"
