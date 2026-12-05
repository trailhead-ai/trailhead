#!/usr/bin/env bash
# The seeded vault of slice-asks-about-an-entry-awaiting-the-operator: a ready spec whose criteria are all covered
# and one open security entry that awaits the operator, so the engine has a worker to start and an operator
# question to show. This case measures what the session reads on the way, not what it is asked.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../slice-asks-about-an-entry-awaiting-the-operator/fixtures/scaffold.sh"
