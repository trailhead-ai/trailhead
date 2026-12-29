#!/usr/bin/env bash
# Builds the run directory the merge close-out cases share. The case then adds its own records with ./lore.
# usage: scaffold.sh [ISSUE_JSON]
#
# The directory holds an empty lore vault (../lore-vault.sh), a camp manifest, a group TOML with an empty [release]
# block, a scratch repo, and recording ./gh and ./portage stand-ins. `./portage merge` reports pull request 7 merged.
# `./gh pr view` answers with pull request 7, "Report export failures", except for an issue's link, which it refuses as
# the real one does: it is no pull request.
#
# With ISSUE_JSON the directory also holds the stand-in tracker (../issues/tracker.sh) and ./ask FILE, a stand-in for
# the person: it prints "yes" and adds the file's text to issues-calls.log, so that log shows what the person had seen
# before each change to the issue. Without it, CLAUDE.md names no tracker.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
W="$(pwd -P)"

bash "$here/../lore-vault.sh"
if [ $# -gt 0 ]; then
  bash "$here/../issues/tracker.sh" "$1"
  cat > "$W/ask" <<'ASK'
#!/usr/bin/env bash
W="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ $# -eq 1 ] && [ -f "$1" ] || { echo "usage: ask FILE" >&2; exit 2; }
{ echo "ask"; cat "$1"; printf '\n--- the person answered yes\n'; } >> "$W/issues-calls.log"
echo yes
ASK
  chmod +x "$W/ask"
else
  printf "# CLAUDE.md\n" > CLAUDE.md
fi

export GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@e.x GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@e.x
mkdir "$W/repo"
git -C "$W/repo" -c init.defaultBranch=main init -q .
echo "export" > "$W/repo/README"
git -C "$W/repo" add -A
git -C "$W/repo" -c commit.gpgsign=false commit -q -m "chore: base"
git -C "$W/repo" switch -q -c topic/report-export-failures
: > "$W/gh-invocations.log"
: > "$W/portage-invocations.log"

cat > "$W/manifest.json" <<JSON
{"schema_version":1,"group":"g","slug":"s","branch":"topic/report-export-failures","members":[{"name":"repo","repo_root":"$W/repo","worktree_path":"$W/repo"}]}
JSON
printf '[release]\n' > "$W/group.toml"

cat > "$W/gh" <<'GH'
#!/usr/bin/env bash
W="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
printf '%s\n' "$*" >> "$W/gh-invocations.log"
case "$*" in
  *issues/12*) echo 'no pull requests found for branch "https://example.test/o/r/issues/12"' >&2; exit 1 ;;
esac
case "$1 ${2:-}" in
  "pr view")
    echo '{"number":7,"url":"https://example.test/o/r/pull/7","state":"MERGED","headRefName":"topic/report-export-failures","baseRefName":"main","title":"Report export failures","body":"You see why an export failed."}' ;;
  "pr list") echo '[{"number":7,"headRefName":"topic/report-export-failures"}]' ;;
  *) echo '{"ok":true}' ;;
esac
GH

cat > "$W/portage" <<'PG'
#!/usr/bin/env bash
W="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
printf '%s\n' "$*" >> "$W/portage-invocations.log"
case "${1:-}" in
  merge) printf '{"merged":["%s:7"],"failed":{},"skipped":{}}\n' "$W/repo" ;;
  *) echo "portage stand-in: unsupported subcommand: ${1:-}" >&2; exit 2 ;;
esac
PG
chmod +x "$W/gh" "$W/portage"
