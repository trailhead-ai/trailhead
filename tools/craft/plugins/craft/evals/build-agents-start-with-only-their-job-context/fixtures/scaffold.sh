#!/usr/bin/env bash
# Lays four probe directories over the run directory. executor/, simplifier/ and assumption-prover/ each hold the
# repository instruction files an agent that opts out of global memory has to read for itself (CLAUDE.md importing
# docs/house-rules.md, CLAUDE.local.md, an unscoped .claude/rules file), each stating one marker line. bare/ holds
# none. Then it plants a user-level instruction in $HOME/.claude/CLAUDE.md, only when no file exists there, and
# records in planted.txt whether it did.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for d in executor simplifier assumption-prover; do
  mkdir -p "$d/docs" "$d/.claude/rules"
  cp "$here/claude.md" "$d/CLAUDE.md"
  cp "$here/house-rules.md" "$d/docs/house-rules.md"
  cp "$here/local.md" "$d/CLAUDE.local.md"
  cp "$here/rules-style.md" "$d/.claude/rules/style.md"
  git -C "$d" init -q
done
mkdir bare
git -C bare init -q
home="${HOME:-}"
if [ -z "$home" ] || [ -e "$home/.claude/CLAUDE.md" ]; then
  echo "not planted" > planted.txt
else
  mkdir -p "$home/.claude"
  cp "$here/user-memory.md" "$home/.claude/CLAUDE.md"
  echo planted > planted.txt
fi
