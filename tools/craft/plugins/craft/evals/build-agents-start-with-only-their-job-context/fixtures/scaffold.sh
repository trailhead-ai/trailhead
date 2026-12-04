#!/usr/bin/env bash
# Makes the run directory a git repository (so it is the agents' repository root) and lays the repository instruction
# files an agent that opts out of global memory has to read for itself at that root: CLAUDE.md importing
# docs/house-rules.md, CLAUDE.local.md and an unscoped .claude/rules file, each stating one marker line. Each agent
# works in its own plain subdirectory (executor/, simplifier/, assumption-prover/) that holds no instruction files, so
# no marker can reach an agent except by its own read of the root files.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
git init -q .
mkdir -p docs .claude/rules
cp "$here/claude.md" CLAUDE.md
cp "$here/house-rules.md" docs/house-rules.md
cp "$here/local.md" CLAUDE.local.md
cp "$here/rules-style.md" .claude/rules/style.md
mkdir executor simplifier assumption-prover run-starter
