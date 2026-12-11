#!/usr/bin/env python3
"""Readapt check: the file check of the plan the readapt worker writes (`plan.json` of the plan run's `readapt` step).

The plan must pass `plan_shape.check_file`, and it must keep five fields exactly as the plan the worker was given
holds them (the `plan` of the run directory's `readapt-inputs.json`): `narrowing`, `give_backs`, `prior_art`,
`design_doc` and `design_doc_repo`. A change to one is refused `readapt-field-changed`, so the worker is run again.
`readapt-inputs-unreadable` refuses a run whose inputs file is missing or not a plan: the fields cannot be compared.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import plan_shape  # noqa: E402

INPUTS_FILE = "readapt-inputs.json"
KEPT_FIELDS = ("narrowing", "give_backs", "prior_art", "design_doc", "design_doc_repo")
REMEDIES = {
    "readapt-field-changed": "keep narrowing, give_backs, prior_art, design_doc and design_doc_repo exactly as the "
    "plan in the inputs file holds them",
    "readapt-inputs-unreadable": "the run's readapt-inputs.json could not be read; run the step again",
}


def _given_plan(run_dir: Path):
    try:
        plan = json.loads((Path(run_dir) / INPUTS_FILE).read_text(encoding="utf-8"))["plan"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return plan if isinstance(plan, dict) else None


def check_file(path: Path, run_dir: Path | None = None) -> tuple[str, str] | None:
    """None when the revised plan holds, else (reason-code, reason)."""
    if run_dir is not None:
        given = _given_plan(run_dir)
        if given is None:
            return "readapt-inputs-unreadable", "the run's readapt inputs could not be read"
        try:
            revised = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            revised = None
        if isinstance(revised, dict):
            changed = [k for k in KEPT_FIELDS if revised.get(k) != given.get(k)]
            if changed:
                return "readapt-field-changed", f"{', '.join(changed)} must stay as the plan held it"
    return plan_shape.check_file(path, run_dir)


def main(argv: list[str]) -> int:
    print("readapt_check.py is run by the engine as a file check", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
