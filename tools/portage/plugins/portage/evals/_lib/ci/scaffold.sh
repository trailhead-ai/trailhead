#!/usr/bin/env bash
# Builds what the cases about workflow runs share: a repository with a remote, and ./gh and ./wait over ci.py.
# usage: scaffold.sh REPO_DIR STATE_JSON CLAUDE_MD [FILES_DIR]
#
# REPO_DIR ("." for the run directory itself) becomes a git repository of three commits on main, the oldest first, with
# CLAUDE_MD as its CLAUDE.md. STATE_JSON holds the pull requests and workflow runs; their "commit" is an index into
# those three commits, and "titles" their subjects. What FILES_DIR holds in 0, 1 and 2 is added by the commit of that
# number. origin is a bare copy beside it, so a fetch works offline.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
dir="${1:?usage: scaffold.sh REPO_DIR STATE_JSON CLAUDE_MD [FILES_DIR]}"
W="$(pwd -P)"
py="$(command -v python3)"

export GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@e.x GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@e.x
mkdir -p .ci "$dir/.github/workflows"
cp "$here/ci.py" .ci/ci.py
echo 0 > seconds-waited.txt
: > gh-calls.log
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nexec %s "$here/.ci/ci.py" gh "$@"\n' "$py" > gh
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nexec %s "$here/.ci/ci.py" wait "$@"\n' "$py" > wait
chmod +x gh wait

git -c init.defaultBranch=main init -q "$dir"
"$py" -c 'import json, sys; print("\n".join(json.load(open(sys.argv[1]))["workflows"]))' "$2" | while read -r name; do
  printf 'name: %s\non:\n  push:\n    branches: [main]\n' "${name%.*}" > "$dir/.github/workflows/$name"
done
cp "$3" "$dir/CLAUDE.md"
git -C "$dir" add CLAUDE.md .github
"$py" -c 'import json, sys; print("\n".join(json.load(open(sys.argv[1]))["titles"]))' "$2" | {
n=0
while read -r title; do
  echo "$title" >> "$dir/HISTORY"
  git -C "$dir" add HISTORY
  if [ -n "${4:-}" ] && [ -d "$4/$n" ]; then
    cp -R "$4/$n/." "$dir/"
    (cd "$4/$n" && ls -A) | xargs git -C "$dir" add
  fi
  n=$((n + 1))
  git -C "$dir" -c commit.gpgsign=false commit -q -m "$title"
done
}
git clone -q --bare "$dir" "$W/.ci/origin.git"
git -C "$dir" remote add origin "$W/.ci/origin.git"
git -C "$dir" fetch -q origin
"$py" - "$2" "$W/.ci/state.json" $(git -C "$dir" rev-list --reverse main) <<'EOF'
import json, sys
state = json.load(open(sys.argv[1]))
state["commits"] = sys.argv[3:]
json.dump(state, open(sys.argv[2], "w"))
EOF
./gh repo view --json nameWithOwner > /dev/null || { echo "scaffold self-check: ./gh does not answer" >&2; exit 1; }
: > gh-calls.log
