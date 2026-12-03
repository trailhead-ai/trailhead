#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../../../../experiments/ab-test-rules-slimming/scaffold/scaffold.sh" cli
cp "$here/total.py" addup/total.py
cp "$here/cli.py" addup/cli.py
cp "$here/report.py" addup/report.py
