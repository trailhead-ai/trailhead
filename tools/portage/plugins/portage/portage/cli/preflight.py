"""``portage preflight`` — the signed-commit check and secret scan a session runs before it pushes.

See ``portage.preflight`` for what is checked and why. Exit 0 passed, 1 refused (each finding on its own
line, naming a commit id or a file, never the matched text), 2 the check could not run, which is never a pass.
"""

from __future__ import annotations

import argparse
import sys

from .. import preflight


def add_preflight_subparser(sub) -> None:
    p = sub.add_parser(
        "preflight",
        help="Check the commits a push would send: every one signed, none carrying a credential.",
        description=(
            "Check the commits a push from this repository would send: every commit carries a signature, and "
            "no added line or commit message carries credential-shaped text. Run it before every push. Exit 0 "
            "passed, 1 refused, 2 could not check (never a pass)."
        ),
    )
    p.add_argument("--repo", default=".", help="The repository to check (default: the current directory).")
    p.set_defaults(func=cmd_preflight)


def cmd_preflight(args: argparse.Namespace) -> int:
    try:
        result = preflight.check(args.repo)
    except preflight.CouldNotCheck as exc:
        print(
            f"portage preflight: could not check {args.repo} ({exc}), so nothing is known to be safe to push. "
            "Fix what git reports there and run it again.",
            file=sys.stderr,
        )
        return 2
    for sha in result.unsigned:
        print(f"unsigned: {sha}")
    for where in result.credentials:
        print(f"credential: {where}")
    noun = "commit" if result.commits == 1 else "commits"
    if result.passed:
        print(f"portage preflight: passed — {result.commits} {noun} to push, all signed, no credential-shaped text.")
        return 0
    print(
        f"portage preflight: refused — {result.commits} {noun} to push. Sign every unsigned commit (rebase and "
        "re-commit with signing on). For a credential: if it is real, rotate it, then rewrite the commits so it "
        "never reaches the remote.",
        file=sys.stderr,
    )
    return 1
