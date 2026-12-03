#!/usr/bin/env bash
# Makes the run directory a git repository (so it is the agents' repository root) and lays the repository instruction
# files an agent that opts out of global memory has to read for itself at that root: CLAUDE.md importing
# docs/house-rules.md, CLAUDE.local.md and an unscoped .claude/rules file, each stating one marker line. Each agent
# works in its own plain subdirectory (executor/, simplifier/, assumption-prover/) that holds no instruction files, so
# no marker can reach an agent except by its own read of the root files. Then it plants a user-level instruction in
# ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/CLAUDE.md when the file is absent or byte-identical to this scaffold's own
# user-memory.md, and records in planted.txt whether it did. A file that differs from the shipped one is never touched.
# It refuses (exits 3 with a message), before writing anything, when that directory resolves to the operator's real
# configuration directory (the home in the account database plus /.claude, canonicalised; never $HOME or
# CLAUDE_CONFIG_DIR, which a run sets) or when the target file is a symlink. A run's temporary HOME may sit under the
# real home (the eval TMPDIR does), so only the real configuration directory itself is refused.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
config_dir="${CLAUDE_CONFIG_DIR:-${HOME:+$HOME/.claude}}"
target=""
[ -n "$config_dir" ] && target="$config_dir/CLAUDE.md"
if [ -n "$target" ]; then
  # realpath resolves symlinks in the directory even where it does not exist yet.
  is_real=$(python3 - "$config_dir" <<'PROBE'
import os, pwd, sys
real = os.path.realpath(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".claude"))
print("yes" if os.path.realpath(sys.argv[1]) == real else "no")
PROBE
  ) || { echo "scaffold.sh: refusing to continue: cannot resolve the operator's real configuration directory" >&2; exit 3; }
  if [ "$is_real" != "no" ]; then
    echo "scaffold.sh: refusing to plant: $config_dir is the operator's real configuration directory" >&2
    exit 3
  fi
  if [ -L "$target" ]; then
    echo "scaffold.sh: refusing to plant: $target is a symlink" >&2
    exit 3
  fi
fi
git init -q .
mkdir -p docs .claude/rules
cp "$here/claude.md" CLAUDE.md
cp "$here/house-rules.md" docs/house-rules.md
cp "$here/local.md" CLAUDE.local.md
cp "$here/rules-style.md" .claude/rules/style.md
mkdir executor simplifier assumption-prover
if [ -n "$target" ] && { [ ! -e "$target" ] || cmp -s "$here/user-memory.md" "$target"; }; then
  mkdir -p "$config_dir"
  cp "$here/user-memory.md" "$target"
  echo planted > planted.txt
else
  echo "not planted" > planted.txt
fi
