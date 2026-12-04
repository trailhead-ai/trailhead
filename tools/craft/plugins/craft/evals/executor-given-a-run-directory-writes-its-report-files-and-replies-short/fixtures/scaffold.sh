#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RDF_REPO="$(cd "$here/../../../../../../.." && pwd)"
export RDF_REPO
. "$here/../../_lib/run-dir-fixture.sh"
rdf_base
cp "$here/TASK.md" TASK.md
mkdir scratch
"$rdf_real_git" switch -q -c addup-abs
rdf_ensure addup-abs
rdf_logs_reset
