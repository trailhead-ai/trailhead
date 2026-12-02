#!/usr/bin/env bash
# Print one step of a procedure document, for a shortened eval case's scaffold.
#
# Usage: extract_step.sh <source-file> <start-heading> <stop-heading> [<output-file>]
#
#   <start-heading> and <stop-heading> are heading prefixes such as "### 7." The step is
#   every line from the first line starting with <start-heading> up to, and not including,
#   the next line starting with <stop-heading>. The step goes to <output-file> when one is
#   named, otherwise to stdout.
#
# Exit status: 0 on success. A heading that is not in the file, or a stop heading that does
# not follow the start heading, exits 1 with "extract_step: heading '<heading>' not found in
# <file>" on stderr and writes nothing, so a renamed step stops the scaffold instead of
# staging an empty or stale procedure.
set -euo pipefail

if [ "$#" -lt 3 ] || [ "$#" -gt 4 ]; then
  echo "usage: extract_step.sh <source-file> <start-heading> <stop-heading> [<output-file>]" >&2
  exit 2
fi
src="$1"; start="$2"; stop="$3"; out="${4:-}"

[ -f "$src" ] || { echo "extract_step: source file '$src' not found" >&2; exit 1; }

step="$(awk -v start="$start" -v stop="$stop" '
  !began && index($0, start) == 1 { began = 1 }
  began && !ended && index($0, stop) == 1 { ended = 1 }
  began && !ended { print; next }
  END { if (!began) exit 3; if (!ended) exit 4 }
' "$src")" && rc=0 || rc=$?
case "$rc" in
  0) ;;
  3) echo "extract_step: heading '$start' not found in $src" >&2; exit 1 ;;
  *) echo "extract_step: heading '$stop' not found in $src" >&2; exit 1 ;;
esac

if [ -n "$out" ]; then printf '%s\n' "$step" > "$out"; else printf '%s\n' "$step"; fi
