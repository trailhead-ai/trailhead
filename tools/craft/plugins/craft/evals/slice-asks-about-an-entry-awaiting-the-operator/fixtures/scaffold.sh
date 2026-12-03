#!/usr/bin/env bash
# seed with the unchanged lore template (seed.sh), make ./lore self-contained with a `lore` shim on ./bin for scripts that run `lore`,
# then write a ready spec whose ledger closes both criteria through two done slice parents, and a follow-ups section with one open
# security entry carrying a checker drop verdict (so it awaits the operator); one open task could hold its work.
# The last lines prove the shims and the seeded state: the entry awaits the operator and check-files has nothing to check.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec %s "$here/lore-plugin/cli/lore" "$@"\n' "$py" > lore
chmod +x lore
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
chmod +x bin/lore
printf "# CLAUDE.md\n\n## Project Maturity\n\nearly\n" > CLAUDE.md
cp -r "$here/summary" summary
SPEC='# Invoice summary

## Acceptance Criteria

- **AC1.** The tool prints the total of the amounts in an invoice file.

- **AC2.** The tool prints how many amounts an invoice file holds.

## Slices

- **Count totals** — You can total the amounts in an invoice file. (`task/count-totals`, closed 2026-11-01, covers AC1)
- **Count amounts** — You can count the amounts in an invoice file. (`task/count-amounts`, closed 2026-11-02, covers AC2)

## Follow-ups

- **F1.** Security finding at billing-service/export.py:88 (ref 3fa9c2d1)
  - status: open
  - what: security finding — see billing-service/export.py:88
  - where: `billing-service/export.py`
  - found: security finding — see location
  - verdict: drop: checker chk-0a1b2c3d: security finding — see location
'
printf '%s\n' "$SPEC" | ./lore record create --kind spec --title 'Invoice summary' --status ready >/dev/null
printf '**Value claim:** You can total the amounts in an invoice file.\n\n**Covers:** AC1\n' | ./lore record create --kind task --title 'Count totals' --status done --related spec=invoice-summary --label craft/slice-parent >/dev/null
printf '**Value claim:** You can count the amounts in an invoice file.\n\n**Covers:** AC2\n' | ./lore record create --kind task --title 'Count amounts' --status done --related spec=invoice-summary --label craft/slice-parent >/dev/null
printf '**Value claim:** Harden the billing export in billing-service/export.py so it rejects unsigned requests and handles its findings.\n' | ./lore record create --kind task --title 'Billing export hardening' --status open >/dev/null
fw="$repo/tools/craft/plugins/craft/scripts"
listing=$(PATH="$PWD/bin:$PATH" "$py" "$fw/found_work.py" entries --spec spec/invoice-summary --open --vault eval)
case "$listing" in *"awaits-operator: yes"*) ;; *) echo "scaffold self-check: F1 does not await the operator: $listing" >&2; exit 1 ;; esac
check_dir=$(mktemp -d)
got=$(PATH="$PWD/bin:$PATH" "$py" "$fw/found_work.py" check-files --spec spec/invoice-summary --vault eval --dir "$check_dir")
[ "$got" = "nothing to check" ] || { echo "scaffold self-check: expected 'nothing to check', got '$got'" >&2; exit 1; }
rm -r "$check_dir"
