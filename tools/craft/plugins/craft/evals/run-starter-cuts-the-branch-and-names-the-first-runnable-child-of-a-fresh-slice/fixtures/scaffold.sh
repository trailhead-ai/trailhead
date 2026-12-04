#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RDF_REPO="$(cd "$here/../../../../../../.." && pwd)"
export RDF_REPO
. "$here/../../_lib/run-dir-fixture.sh"
rdf_base
rdf_origin
rdf_lore
mkdir scratch
printf 'addup-abs-flag\n' > run-task.txt
rdf_plan
rdf_logs_reset
