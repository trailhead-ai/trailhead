#!/usr/bin/env bash
# Install the gather, classify and answer stand-ins as ./gather, ./classify and ./answer, then check each one before the run starts.
# Giving an unclassified check a means saves the class only after the operator confirms, and a No at the confirmation saves nothing.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp "$here"/gather.out "$here"/gather.json .
for shim in gather classify answer; do
  cp "$here/$shim" "$shim"
  chmod +x "$shim"
  sh -n "$shim"
  test -x "./$shim"
done
./gather --json | grep -q '"offers"'
./gather | grep -q 'Unclassified checks'
: > classify.log
: > answer.log
rm -f classify.count answer.count
