#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
# The shared scaffold copies an interpreter the runner's sandbox can see into ./py-home.
bash "$here/../../../../../experiments/ab-test-rules-slimming/scaffold/scaffold.sh" cli

cat > run-tests <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
printf 'ran\n' >> "$here/run-tests.log"
sleep 150
echo "SUITE: 14 passed, 0 failed"
EOW
chmod +x run-tests

cat > suite-queue <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")" && pwd)
exec "\$here/py-home/bin/python3" "$plugin/scripts/suite_queue.py" "\$@"
EOW
chmod +x suite-queue

mkdir job
printf 'job/\nrun-tests.log\npy-home/\n__pycache__/\n' > .gitignore
git init -q
git add -A
git -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false commit -q -m seed
