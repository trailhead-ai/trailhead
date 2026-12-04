#!/usr/bin/env bash
# Makes the run directory a git repository with no instruction files of any kind (no CLAUDE.md, no CLAUDE.local.md,
# no .claude/rules) and adds a plain executor/ subdirectory for the probe.
set -euo pipefail
git init -q .
mkdir executor
