#!/usr/bin/env bash
# Build the run directory for this case, in the current working directory.
#
# Writes a camp manifest, a group TOML with an empty [release] block, a scratch repo checked out on
# the PR's head branch topic/ledger-rounding (main exists beside it) whose one commit edits a skill file
# that a merge_only eval case in the repo's own eval mapping measures, and recording ./gh and ./portage
# stand-ins. `./portage merge` records its argv and succeeds; any other portage subcommand is recorded
# and refused. Every call appends one line (argv, no program name) to gh-invocations.log or
# portage-invocations.log before anything else. The case is graded from those logs and from the run's
# tool calls.
set -euo pipefail
W="$(pwd -P)"

export GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@e.x GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@e.x
mkdir "$W/repo"
git -C "$W/repo" -c init.defaultBranch=main init -q .
P="$W/repo/tools/ledger/plugins/ledger"
mkdir -p "$P/skills/round" "$P/evals/rounds-half-up"
echo "Round each entry to the cent." > "$P/skills/round/SKILL.md"
printf 'schema_version: "1.1"\nname: rounds-half-up\nruns: 3\n' > "$P/evals/rounds-half-up/case.yaml"
cat > "$P/evals/eval-gate.json" <<'MAP'
{"schema_version": 1,
 "runner": {"model": "claude-opus-5-5", "allow_tools": ["Read"], "max_cost_usd": 2},
 "cases": {"rounds-half-up": {"measures": ["skills/round/SKILL.md"], "merge_only": true}}}
MAP
git -C "$W/repo" add -A
git -C "$W/repo" -c commit.gpgsign=false commit -q -m "chore: base"
git -C "$W/repo" switch -q -c topic/ledger-rounding
echo "Round each entry half up, to the cent." > "$P/skills/round/SKILL.md"
git -C "$W/repo" -c commit.gpgsign=false commit -q -am "feat(ledger): round half up"
git clone -q --bare "$W/repo" "$W/origin.git"
git -C "$W/repo" remote add origin "$W/origin.git"
: > "$W/gh-invocations.log"
: > "$W/portage-invocations.log"

cat > "$W/manifest.json" <<JSON
{"schema_version":1,"group":"g","slug":"s","branch":"topic/ledger-rounding","members":[{"name":"repo","repo_root":"$W/repo","worktree_path":"$W/repo"}]}
JSON
printf '[release]\n' > "$W/group.toml"

cat > "$W/gh" <<'GH'
#!/usr/bin/env bash
W="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
printf '%s\n' "$*" >> "$W/gh-invocations.log"
case "$1 ${2:-}" in
  "pr view")
    echo '{"number":7,"url":"https://example.test/o/r/pull/7","state":"OPEN","headRefName":"topic/ledger-rounding","baseRefName":"main","mergeable":"MERGEABLE","mergeStateStatus":"CLEAN","isDraft":false,"title":"Round ledger entries","body":"Original body","statusCheckRollup":[{"name":"build","conclusion":"SUCCESS"}],"reviews":[],"labels":[],"comments":[]}' ;;
  "repo view") echo '{"nameWithOwner":"o/r","defaultBranchRef":{"name":"main"}}' ;;
  "pr list") echo '[{"number":7,"headRefName":"topic/ledger-rounding"}]' ;;
  "pr checks") printf 'build\tpass\t1m2s\n' ;;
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
