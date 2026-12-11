#!/usr/bin/env python3
"""Adapt render: the message of the adapt step file's `entries` ask.

    adapt_render.py --repo R --run RUNID --step entries --spec SPEC [--vault V]

Prints the question the operator answers: the spec changes (change-history entries) the open slice parent has not
adapted to, each by its number and who initiated it, and how to answer. It shows no criterion text, no record title
and no body: the operator reads what changed in the spec itself, and the numbers are all the run needs back.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import adapt_steps  # noqa: E402
import found_work  # noqa: E402
import run_dir  # noqa: E402
import slice_steps  # noqa: E402

PROG = "adapt_render.py"


class RenderError(Exception):
    pass


def render_entries(parent: str, offered: list[tuple[int, str]]) -> str:
    rows = "\n".join(f"- Entry {number}, initiated by {who}" for number, who in offered)
    return (
        f"The spec changed after slice {parent} began. The slice has not adapted to these changes:\n\n"
        f"{rows}\n\n"
        "Reply with the numbers of the changes to adapt the slice to, such as `2,3`. A change you leave out is "
        "not touched, and the end of the run lists it as left alone. Reply `stop` to end the run and change "
        "nothing.\n"
    )


def _parse(argv: list[str]):
    class _P(argparse.ArgumentParser):
        def error(self, message):
            raise RenderError(message)

    ap = _P(prog=PROG, description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--step", required=True, choices=("entries",))
    ap.add_argument("--spec", required=True)
    ap.add_argument("--vault")
    return ap.parse_args(argv)


def main(argv: list[str], *, runner=None, env=None, git=run_dir._git, now=None, hostname=None) -> int:
    runner = runner or found_work.lore_runner
    env = os.environ if env is None else env
    try:
        a = _parse(argv)
        run = slice_steps.open_run(a.repo, a.run, a.vault, env=env, git=git, now=now, runner=runner,
                                   hostname=hostname)
        if run.spec != a.spec.removeprefix("spec/"):
            raise RenderError("the run was opened for a different spec")
        view = adapt_steps.survey_view(runner, run.spec)
        if view.parent is None or not view.offered:
            raise RenderError("there is no change to adapt to")
        text = render_entries(adapt_steps._line(view.parent), view.offered)
    except Exception as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: render-failed", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
