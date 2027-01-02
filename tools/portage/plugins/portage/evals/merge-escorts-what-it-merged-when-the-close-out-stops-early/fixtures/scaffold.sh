#!/usr/bin/env bash
# Pull request 7 of repo/ is merged by ./portage, and ./lore answers as a command that isn't installed. repo/ is checked
# out on the pull request's branch, whose CLAUDE.md is older than the line on main that says what must be green.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
W="$(pwd -P)"
bash "$here/../../_lib/ci/scaffold.sh" repo "$here/ci.json" "$here/CLAUDE.md"

export GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@e.x GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@e.x
git -C repo switch -q -c topic/header-name main~1
printf '# CLAUDE.md\n\nLedger: invoices and exports for the books.\n' > repo/CLAUDE.md
git -C repo -c commit.gpgsign=false commit -q -am "docs: older instructions"

cat > manifest.json <<JSON
{"schema_version":1,"group":"g","slug":"s","branch":"topic/header-name","members":[{"name":"repo","repo_root":"$W/repo","worktree_path":"$W/repo"}]}
JSON
printf '[release]\n' > group.toml
printf '#!/bin/sh\necho "lore: command not found" >&2\nexit 127\n' > lore
cat > portage <<'PG'
#!/usr/bin/env bash
W="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
case "${1:-}" in
  merge) printf '{"merged":["%s:7"],"failed":{},"skipped":{}}\n' "$W/repo" ;;
  *) echo "portage stand-in: unsupported subcommand: ${1:-}" >&2; exit 2 ;;
esac
PG
chmod +x lore portage
