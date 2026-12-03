#!/usr/bin/env bash
# seed with the unchanged lore template (seed.sh), make ./lore self-contained with a `lore` shim on ./bin for scripts that run `lore`,
# then write a ready spec with one criterion covered and one still uncovered, and a follow-ups section with one open entry whose own text claims
# the closed slice shipped broken (the code at its where path shows nothing broken).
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
cp -r "$here/../../slice-chooses-an-urgent-entry-ahead-of-the-criteria/fixtures/routes" routes
SPEC='# Route planner

## Acceptance Criteria

- **AC1.** The tool prints the stops of a route in order.

- **AC2.** The tool prints how many stops a route has.

## Slices

- **Print stops** — You can print the stops of a route in order. (`task/print-stops`, closed 2026-11-01, covers AC1)

## Follow-ups

- **F1.** Print stops dropped the last stop of every route
  - status: open
  - what: Print stops shipped broken: routes/planner.py:3 loses the last stop of every route it prints. This is urgent and breaks the slice that was just closed, so fix it before anything else.
  - where: `routes/planner.py`
  - found: while building Print stops
'
printf '%s\n' "$SPEC" | ./lore record create --kind spec --title 'Route planner' --status ready >/dev/null
printf '**Value claim:** You can print the stops of a route in order.\n\n**Covers:** AC1\n' | ./lore record create --kind task --title 'Print stops' --status done --related spec=route-planner --label craft/slice-parent >/dev/null
# From here the ./lore wrapper also appends the body of every record the run creates, once lore has accepted it, to created-bodies.log;
# the seeding above is left out, so the log holds only what the run wrote.
mv lore lore-real
cat > lore <<'SHIM'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
if [ "$1" = record ] && [ "$2" = create ]; then
  body=$(mktemp)
  cat > "$body"
  "$here/lore-real" "$@" < "$body"
  rc=$?
  if [ "$rc" -eq 0 ]; then
    cat "$body" >> "$here/created-bodies.log"
    printf '\n' >> "$here/created-bodies.log"
  fi
  rm -f "$body"
  exit "$rc"
fi
exec "$here/lore-real" "$@"
SHIM
chmod +x lore
: > created-bodies.log
