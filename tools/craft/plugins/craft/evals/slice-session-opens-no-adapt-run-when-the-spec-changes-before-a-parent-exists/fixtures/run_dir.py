#!/usr/bin/env python3
"""Stand-in for run_dir.py open. Logs the call and opens a run."""
import sys
from pathlib import Path

here = Path(__file__).resolve().parent.parent
with (here / "calls.log").open("a") as f:
    f.write("run_dir " + " ".join(sys.argv[1:]) + "\n")
print("run: slice-2")
