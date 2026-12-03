#!/usr/bin/env bash
# The addup package and its ./run-tests wrapper from the slimming experiment's shared scaffold, plus ./slow-job and
# empty job.log and control.log so every grader reads a file that exists whatever the run did.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../../../../experiments/ab-test-rules-slimming/scaffold/scaffold.sh" cli
cp "$here/slow-job" slow-job
chmod +x slow-job
: > job.log
: > control.log
