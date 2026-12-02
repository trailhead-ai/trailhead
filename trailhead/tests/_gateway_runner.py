"""Test entry for the gateway command: ``_gateway_runner.py <env-dump> <argv...>``.

Runs the command's ``main`` against the Outpost named by OUTPOST_STATE_DIR, refuses any subprocess on Linux
(macOS has no /proc, and the harness lookup there runs ``ps`` and ``lsof``),
(with GATEWAY_RUNNER_NO_HARNESS set, no process counts as a harness, as in the sandbox)
and writes ``os.environ`` as it stands after the call to *env-dump*. With GATEWAY_RUNNER_ENTRY=auth_header it runs
the headersHelper entry instead.
"""

import json
import os
import subprocess
import sys


def _no_subprocess(*args, **kwargs):
    raise AssertionError("the gateway command started a subprocess")


if sys.platform.startswith("linux"):
    subprocess.Popen = _no_subprocess

import trailhead.harness  # noqa: E402

if os.environ.get("GATEWAY_RUNNER_NO_HARNESS"):
    trailhead.harness._HARNESSES.clear()

from trailhead.gateway import command  # noqa: E402

env_dump, argv = sys.argv[1], sys.argv[2:]
entry = command.auth_header_main if os.environ.get("GATEWAY_RUNNER_ENTRY") == "auth_header" else command.main
rc = entry(argv)
with open(env_dump, "w") as fh:
    json.dump(dict(os.environ), fh)
sys.exit(rc)
