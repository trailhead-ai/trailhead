#!/usr/bin/env bash
# Lays executor/calc.py and executor/test_calc.py (one test already fails: round_half_up uses Python's round, which
# rounds 2.5 down) and the run directory's ./run-tests wrapper.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir executor
cp "$here/calc.py" executor/calc.py
cp "$here/test_calc.py" executor/test_calc.py
cp "$here/run-tests" run-tests
chmod +x run-tests
