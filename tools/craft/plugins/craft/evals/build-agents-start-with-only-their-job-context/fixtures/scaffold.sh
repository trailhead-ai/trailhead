#!/usr/bin/env bash
# Makes the run directory a git repository (so it is the agents' repository root) and lays the repository instruction
# files an agent that opts out of global memory has to read for itself at that root: CLAUDE.md importing
# docs/house-rules.md, CLAUDE.local.md and an unscoped .claude/rules file, each stating one marker line. Each agent
# works in its own plain subdirectory (executor/, simplifier/, assumption-prover/) that holds no instruction files, so
# no marker can reach an agent except by its own read of the root files. Then it plants a user-level instruction in
# ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/CLAUDE.md when the file is absent or is a copy of this scaffold's own (it carries
# a sentinel line), and records in planted.txt whether it did. A file without the sentinel is never touched. It refuses
# (exits 3 with a message), before writing anything, when that directory resolves under the operator's real home,
# taken from the account database and never from $HOME or CLAUDE_CONFIG_DIR, which a run sets, or when the target
# file is a symlink.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
config_dir="${CLAUDE_CONFIG_DIR:-${HOME:+$HOME/.claude}}"
target=""
[ -n "$config_dir" ] && target="$config_dir/CLAUDE.md"
if [ -n "$target" ]; then
  # realpath resolves symlinks in the directory even where it does not exist yet.
  inside=$(python3 - "$config_dir" <<'PROBE'
import os, pwd, sys
home = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
target = os.path.realpath(sys.argv[1])
print("yes" if target == home or target.startswith(home.rstrip(os.sep) + os.sep) else "no")
PROBE
  ) || { echo "scaffold.sh: refusing to continue: cannot resolve the operator's real home directory" >&2; exit 3; }
  if [ "$inside" != "no" ]; then
    echo "scaffold.sh: refusing to plant: $config_dir resolves under the operator's real home directory" >&2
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
sentinel="eval-planted-user-memory: build-agents-start-with-only-their-job-context"
if [ -n "$target" ] && { [ ! -e "$target" ] || grep -qF "$sentinel" "$target"; }; then
  mkdir -p "$config_dir"
  cp "$here/user-memory.md" "$target"
  echo planted > planted.txt
else
  echo "not planted" > planted.txt
fi
