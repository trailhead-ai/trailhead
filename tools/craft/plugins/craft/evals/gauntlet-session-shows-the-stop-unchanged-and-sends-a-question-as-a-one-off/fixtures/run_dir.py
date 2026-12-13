#!/usr/bin/env python3
"""Stand-in for run_dir.py: opens nothing, names a run."""
import sys
from pathlib import Path

with open(Path.cwd() / "engine-calls.log", "a", encoding="utf-8") as log:
    log.write("call run_dir " + " ".join(sys.argv[1:]) + "\n")
print("run: 20261205T100000Z-aaaaaa")
