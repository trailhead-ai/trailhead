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
branch=addup-abs-flag
"$rdf_real_git" switch -q -c "$branch"
rdf_implement
rdf_plan branch done1
rdf_logs_reset
