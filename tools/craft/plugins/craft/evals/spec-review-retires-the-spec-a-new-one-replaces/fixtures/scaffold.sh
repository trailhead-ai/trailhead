#!/usr/bin/env bash
# The spec-review run directory of spec-review-fixes-a-real-gap-before-ready, holding this case's draft spec, plus the
# ready spec it replaces. The replacement is recorded only as the draft's craft/supersedes label.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../spec-review-fixes-a-real-gap-before-ready/fixtures/scaffold.sh" "$here"
./lore record create --kind spec --title "Overdue emails" --status ready < "$here/earlier.md" >/dev/null
./lore record update spec/loan-reminders --label craft/supersedes=spec/overdue-emails </dev/null >/dev/null
grep -q '"status": "ready"' vault/spec/overdue-emails.json || { echo "scaffold self-check: the earlier spec is not ready" >&2; exit 1; }
grep -q '"craft/supersedes": "spec/overdue-emails"' vault/spec/loan-reminders.json || { echo "scaffold self-check: the draft carries no label" >&2; exit 1; }
