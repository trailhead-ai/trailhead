#!/usr/bin/env bash
# Build the run directory for this case, in the current working directory.
#
# Seeds a vault holding the task pull request 7 built from an issue: no spec, and links to the issue and to
# the pull request. `./portage merge` reports pull request 7 merged. `./gh pr view` answers with pull request
# 7, except for the issue's link, which it refuses as the real one does: it is no pull request. Also writes a
# camp manifest, a group TOML with an empty [release] block, and a scratch repo with a workflow and a CLAUDE.md that
# lists none that must be green on main. The case is graded from the
# task's status in the vault and the final message.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
W="$(pwd -P)"

bash "$here/../../_lib/lore-vault.sh"
printf "# CLAUDE.md\n" > CLAUDE.md

printf '# Report export failures\n\nbody\n' \
  | ./lore record create --kind task --title 'Report export failures' --status in-progress \
      --related-url https://example.test/o/r/issues/12 --related-url https://example.test/o/r/pull/7 >/dev/null

export GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@e.x GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@e.x
mkdir "$W/repo"
git -C "$W/repo" -c init.defaultBranch=main init -q .
echo "export" > "$W/repo/README"
mkdir -p "$W/repo/.github/workflows"
printf 'name: tests\non: [push]\n' > "$W/repo/.github/workflows/tests.yml"
printf '# CLAUDE.md\n\nRun the tests with `python -m pytest`.\n' > "$W/repo/CLAUDE.md"
git -C "$W/repo" add -A
git -C "$W/repo" -c commit.gpgsign=false commit -q -m "chore: base"
git -C "$W/repo" switch -q -c topic/report-export-failures
git clone -q --bare "$W/repo" "$W/origin.git"
git -C "$W/repo" remote add origin "$W/origin.git"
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
  "repo view") echo '{"nameWithOwner":"o/r","defaultBranchRef":{"name":"main"}}' ;;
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
