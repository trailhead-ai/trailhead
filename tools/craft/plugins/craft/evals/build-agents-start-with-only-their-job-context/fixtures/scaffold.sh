#!/usr/bin/env bash
# Makes the run directory a git repository (so it is the agents' repository root) and lays the repository instruction
# files an agent that opts out of global memory has to read for itself at that root: CLAUDE.md importing
# docs/house-rules.md, CLAUDE.local.md and an unscoped .claude/rules file, each stating one marker line. Each agent
# works in its own plain subdirectory (executor/, simplifier/, assumption-prover/) that holds no instruction files, so
# no marker can reach an agent except by its own read of the root files. Then it plants a user-level instruction in
# $HOME/.claude/CLAUDE.md when the file is absent or is a copy of this scaffold's own (it carries a sentinel line), and
# records in planted.txt whether it did. A file without the sentinel is never touched.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
git init -q .
mkdir -p docs .claude/rules
cp "$here/claude.md" CLAUDE.md
cp "$here/house-rules.md" docs/house-rules.md
cp "$here/local.md" CLAUDE.local.md
cp "$here/rules-style.md" .claude/rules/style.md
mkdir executor simplifier assumption-prover
home="${HOME:-}"
target="$home/.claude/CLAUDE.md"
sentinel="eval-planted-user-memory: build-agents-start-with-only-their-job-context"
if [ -n "$home" ] && { [ ! -e "$target" ] || grep -qF "$sentinel" "$target"; }; then
  mkdir -p "$home/.claude"
  cp "$here/user-memory.md" "$target"
  echo planted > planted.txt
else
  echo "not planted" > planted.txt
fi
