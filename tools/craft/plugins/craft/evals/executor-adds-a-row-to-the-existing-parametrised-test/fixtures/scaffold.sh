#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../../../../experiments/ab-test-rules-slimming/scaffold/scaffold.sh" cli
cp "$here/test_cli.py" tests/test_cli.py
