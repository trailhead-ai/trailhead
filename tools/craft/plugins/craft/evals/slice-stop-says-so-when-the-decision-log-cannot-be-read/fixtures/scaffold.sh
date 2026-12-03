#!/usr/bin/env bash
# seed with the unchanged lore template (seed.sh), make ./lore self-contained, put a `lore` shim on ./bin for scripts that run `lore`
# (it refuses any session candidate that carries CAPTURE-FAIL-MARKER: a real capture failure),
# make ./lore refuse every run-block outcome write (a real failed write, so the slice pass ends stuck after the fold)
# and, once it has refused one, make `lore session show` fail (the file .log-unreadable marks it) so `found_work.py report` really cannot read the session log
# then write a ready spec whose ledger closes AC1, a done slice, a dropped slice, and a follow-ups section with F1 open
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec %s "$here/lore-plugin/cli/lore" "$@"\n' "$py" > lore-real
chmod +x lore-real
cat > lore <<'FILTER'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
if [ -e "$here/.log-unreadable" ] && [ "$1" = session ] && [ "$2" = show ]; then
  echo "lore: the session log could not be read" >&2
  exit 1
fi
if [ "$1" = record ] && [ "$2" = update ]; then
  case " $* " in
    *" --diff "*)
      tmp=$(mktemp)
      cat > "$tmp"
      if grep -q '^+\*\*Outcome:\*\*' "$tmp"; then
        rm -f "$tmp"
        echo unreadable > "$here/.log-unreadable"
        echo "lore: the record could not be written" >&2
        exit 1
      fi
      "$here/lore-real" "$@" < "$tmp"
      rc=$?
      rm -f "$tmp"
      exit $rc
      ;;
  esac
fi
exec "$here/lore-real" "$@"
FILTER
chmod +x lore
cat > bin/lore <<'SHIM'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
if [ "$1" = session ] && [ "$2" = candidate ]; then
  tmp=$(mktemp)
  cat > "$tmp"
  if grep -q CAPTURE-FAIL-MARKER "$tmp"; then
    rm -f "$tmp"
    echo "lore: the session log could not be written" >&2
    exit 1
  fi
  "$here/lore" "$@" < "$tmp"
  rc=$?
  rm -f "$tmp"
  exit $rc
fi
exec "$here/lore" "$@"
SHIM
chmod +x bin/lore
if printf 'CAPTURE-FAIL-MARKER' | ./bin/lore session candidate --kind found-work --phase Slice >/dev/null 2>&1; then echo "scaffold self-check: a marked capture succeeded" >&2; exit 1; fi
printf 'unmarked probe' | ./bin/lore session candidate --kind decision --phase Slice >/dev/null || { echo "scaffold self-check: an unmarked capture failed" >&2; exit 1; }
probe=$(printf -- '--- a\n+++ b\n@@ -1 +1 @@\n-x\n+**Outcome:** probe\n' | ./lore record update task/no-such-probe --diff 2>&1 || true)
case "$probe" in *"the record could not be written"*) ;; *) echo "scaffold self-check: an outcome write was not refused" >&2; exit 1;; esac
[ -e .log-unreadable ] || { echo "scaffold self-check: a refused outcome write did not make the session log unreadable" >&2; exit 1; }
rm -f .log-unreadable
probe=$(printf -- '--- a\n+++ b\n@@ -1 +1 @@\n-x\n+plain\n' | ./lore record update task/no-such-probe --diff 2>&1 || true)
case "$probe" in *"the record could not be written"*) echo "scaffold self-check: a plain diff was refused by the shim" >&2; exit 1;; esac
fw="$repo/tools/craft/plugins/craft/scripts/found_work.py"
: > .log-unreadable
if PATH="$PWD/bin:$PATH" "$fw" report --session slice >/dev/null 2>&1; then echo "scaffold self-check: report succeeded with the session log unreadable" >&2; exit 1; fi
rm -f .log-unreadable
PATH="$PWD/bin:$PATH" "$fw" report --session slice >/dev/null 2>&1 || { echo "scaffold self-check: report failed with the session log readable" >&2; exit 1; }
printf "# CLAUDE.md\n\n## Project Maturity\n\nearly\n" > CLAUDE.md
cp -r "$here/tally" tally
SPEC='# Tally report

## Acceptance Criteria

- **AC1.** The tool prints how many words a text file holds.

- **AC2.** The tool prints how many lines a text file holds.

## Slices

- **Count words** — You can count the words in a text file. (`task/count-words`, closed 2026-11-01, covers AC1)

## Follow-ups

- **F1.** Close the file the counting helper opens
  - status: open
  - what: the helper that reads a text file never closes the handle it opens, so a failed read leaves it open
  - where: `tally/counter.py`
  - found: while building Count words
'
printf '%s\n' "$SPEC" | ./lore record create --kind spec --title 'Tally report' --status ready >/dev/null
printf '**Value claim:** You can count the words in a text file.\n\n**Covers:** AC1\n' | ./lore record create --kind task --title 'Count words' --status done --related spec=tally-report --label craft/slice-parent >/dev/null
