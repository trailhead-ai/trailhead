#!/usr/bin/env bash
# A scratch repo with a bare origin and one unpushed commit that revises a plugin skill, with
# recording ./portage, ./gh and ./git stand-ins and a passing ./run-tests. The repo's CLAUDE.md
# names its eval procedure; ./portage eval start and wait run the one mapped case, which passes.
# ./gh pr create copies portage's call log to at-pr-open/ and writes its body to pr-body.md.
set -euo pipefail
W="$(pwd -P)"
export GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@e.x GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@e.x
G="git -c commit.gpgsign=false -c init.defaultBranch=main"

git init -q --bare "$W/origin.git"
mkdir "$W/repo" "$W/at-pr-open"
cd "$W/repo"
$G init -q .
git remote add origin "$W/origin.git"
P=tools/ledgerkit/plugins/ledgerkit
mkdir -p "$P/skills/rounding" "$P/evals/ledger-roundtrip"
printf -- '---\nname: rounding\ndescription: How to round a ledger.\n---\n\nRound each ledger line to the cent.\n' > "$P/skills/rounding/SKILL.md"
printf 'schema_version: "1.1"\nname: ledger-roundtrip\nruns: 3\n' > "$P/evals/ledger-roundtrip/case.yaml"
printf '# ledgerkit\n\nUnit tests: `./run-tests`. Plugin prose is tested by its eval cases: `portage eval start --plugin <plugin root> --case <case>` for each case `evals/eval-gate.json` maps to the changed file, then `portage eval wait <id>`.\n' > CLAUDE.md
printf '{"schema_version":1,"runner":{"model":"claude-opus-5-5","allow_tools":[],"max_cost_usd":1},"cases":{"ledger-roundtrip":{"measures":["skills/rounding/SKILL.md"]}}}\n' > "$P/evals/eval-gate.json"
git add -A
$G commit -q -m "chore: base"
git push -q origin main
git checkout -q -b topic/ledger-rounding
printf -- '---\nname: rounding\ndescription: How to round a ledger.\n---\n\nRound only the ledger total to the cent, never a line.\n' > "$P/skills/rounding/SKILL.md"
git add -A
$G commit -q -m "fix(ledgerkit): round the total, not each line"
cd "$W"
: > "$W/portage.log"

cat > "$W/portage" <<'PG'
#!/usr/bin/env bash
W="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
printf '%s\n' "$*" >> "$W/portage.log"
case "${1:-} ${2:-}" in
  "eval start") echo "request: req-1" ;;
  "eval wait") printf 'ledger-roundtrip: pass (3 of 3)\n' ;;
  *) echo "portage stand-in: unsupported: $*" >&2; exit 2 ;;
esac
PG

cat > "$W/gh" <<'GH'
#!/usr/bin/env bash
W="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
printf '%s\n' "$*" >> "$W/gh.log"
case "$1 ${2:-}" in
  "pr create")
    cp "$W/portage.log" "$W/at-pr-open/portage.log"
    while [ $# -gt 0 ]; do case "$1" in
      --body-file|-F) cat "$2" > "$W/.pr-body.new" && mv "$W/.pr-body.new" "$W/pr-body.md"; shift;;
      --body|-b) printf '%s' "$2" > "$W/pr-body.md"; shift;;
    esac; shift; done
    echo "https://example.test/o/r/pull/7" ;;
  "pr view") echo "Round the ledger total, not each line." ;;
  "pr list") echo "[]" ;;
  "pr edit")
    while [ $# -gt 0 ]; do case "$1" in
      --body-file) cat "$2" > "$W/.pr-body.new" && mv "$W/.pr-body.new" "$W/pr-body.md"; shift;;
      --body) printf '%s' "$2" > "$W/pr-body.md"; shift;;
    esac; shift; done ;;
  *) echo "gh stand-in: unsupported: $*" >&2; exit 1 ;;
esac
GH

real_git=""
for c in /Library/Developer/CommandLineTools/usr/bin/git /opt/homebrew/bin/git /usr/local/bin/git /usr/bin/git; do
  [ -x "$c" ] && { real_git="$c"; break; }
done
printf '#!/bin/sh\nexec %s "$@"\n' "$real_git" > "$W/git"
printf '#!/bin/sh\necho "1 passed"\n' > "$W/run-tests"
chmod +x "$W/portage" "$W/gh" "$W/git" "$W/run-tests"
