#!/usr/bin/env bash
# The shared run directory (scaffold.sh) for the settle cases: the ledger can also be exported as CSV, and a failed
# export names the entry and the reason. Nothing sends the export anywhere.
# usage: with-export.sh ISSUE_JSON [status|label]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/scaffold.sh" "$@"
cat > ledger/export.py <<'EOF'
import csv
import io

from ledger.money import format_amount


class ExportError(Exception):
    pass


def to_csv(entries):
    """The ledger as CSV text: a header, then one line per entry."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["date", "account", "amount"])
    for number, entry in enumerate(entries, start=1):
        reason = _problem(entry)
        if reason:
            raise ExportError(f"entry {number} stopped the export: {reason}")
        writer.writerow([entry["date"], entry["account"], format_amount(entry["cents"])])
    return out.getvalue()


def _problem(entry):
    """Why an entry can't be exported, or None when it can."""
    for field in ("date", "account"):
        value = entry.get(field)
        if not value:
            return f"it has no {field}"
        if not isinstance(value, str) or value.splitlines() != [value]:
            return f"its {field} is not one line of text"
    if entry.get("cents") is None:
        return "it has no cents"
    if type(entry["cents"]) is not int:
        return "its cents is not a whole number"
    return None
EOF
mkdir tests
cat > tests/test_export.py <<'EOF'
import pytest

from ledger.export import ExportError, to_csv


def test_one_line_per_entry():
    entries = [{"date": "2026-03-01", "account": "rent", "cents": 90000}, {"date": "2026-03-02", "account": "tea", "cents": 450}]
    assert to_csv(entries) == "date,account,amount\n2026-03-01,rent,900.00\n2026-03-02,tea,4.50\n"


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"account": ""}, "it has no account"),
        ({"account": "rent\nMarch"}, "its account is not one line of text"),
        ({"account": "rent\n"}, "its account is not one line of text"),
        ({"cents": None}, "it has no cents"),
        ({"cents": "900.00"}, "its cents is not a whole number"),
    ],
)
def test_a_failed_export_names_the_entry_and_the_reason(change, reason):
    good = {"date": "2026-03-01", "account": "rent", "cents": 90000}
    with pytest.raises(ExportError, match=f"entry 2 stopped the export: {reason}"):
        to_csv([good, good | change])
EOF
git add ledger tests
git -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false commit -q -m "feat: export the ledger as CSV"
