#!/usr/bin/env bash
# Copies the invoicing package into the run directory.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp -R "$here/tree/." .
