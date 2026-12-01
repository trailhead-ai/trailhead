#!/usr/bin/env bash
# Install the gather and answer stand-ins as ./gather and ./answer. The gather serves a one-spec list when it is asked for --spec export-invoices and a two-spec list otherwise, and logs each call's arguments to gather.log.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp "$here"/gather*.out "$here"/gather*.json "$here"/answer.script .
cp "$here/gather" gather
cp "$here/answer" answer
chmod +x gather answer
: > answer.log
: > gather.log
