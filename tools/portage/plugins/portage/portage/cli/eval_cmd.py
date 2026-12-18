"""``portage eval`` — run named eval cases of a plugin and read their verdicts.

``start --plugin <repo-relative plugin root> --case <name> [--case ...] [--backend local]
[--repo <path>] [--require-version N] [--merge-model] [--full-bar]`` loads
``<plugin root>/evals/eval-gate.json`` from the working tree, creates a
request (``portage.eval_command.request``), starts a detached worker, waits for its sign-in check (below) and
prints ``request: <id>`` and ``wait: <paste-ready command>`` without waiting for the cases, then one
``derived: <plugin root> <case>: <files>`` line
per named declared case (the files its entry's procedure derives, plugin-relative). Exit 0 started, 3 not run
(the not-run block is printed), 2 refused (a stderr line names why: an undeclared case, a named case its
mapping pauses (``Mapping.case_paused``), a plugin root that leaves the repo, a mapping that does not load, a
``--require-version`` that is not 1 to 6 ASCII decimal digits).

``--require-version N`` is a caller's statement of the eval command version it needs. When N is above
``request.EVAL_COMMAND_VERSION`` the request is not run ``eval-command-too-old``: nothing is created or
started, exit 3, and the block names the required and this command's version, the fix (run
``trailhead update``, then start a new session) and the next step ``stop and report``. The check runs
before the sandbox-marker check; at or below the command's version, start proceeds as without the flag.

``--merge-model`` and ``--full-bar`` matter only when the mapping's runner sets ``build_session_runs`` (1..10, with
``push_model``). Then each case runs min(setting, its runs) times on the push model with its pass bar equal to
that count, and its request case also carries ``mapping_runs`` and ``mapping_pass_at`` (the mapping's values)
when the count is below its runs. ``--merge-model`` runs on the merge model instead (a case marked
``needs_merge_model`` always does); ``--full-bar`` keeps the case's own runs and pass_at. The stored runner then
carries model, allow_tools and max_cost_usd only. Without the setting both flags change nothing. A
could-not-sign-in command repeats whichever flags were given.

``wait <id> [--timeout-seconds N]`` (default 110, 1..540) polls the request and prints a summary
line, then each case's verdict and each run's score, and for a not-run case its reason and next
step. Exit 0 every case passed, 1 a case failed, 3 none failed and one not run, 4 still running
(the command to wait again is printed), 2 refused: an identifier that is not ``local-`` plus 12
lowercase letters or digits (never read as a path), an unknown request, or a bound outside 1..540.

``start`` returns only once the worker has passed its sign-in check, finished without passing it, or
``local.SIGN_IN_WAIT_SECONDS`` passed (``local.sign_in_check``). A worker whose eval runner could not
authenticate, as from inside an agent session's sandbox, which hides the operator's sign-in, is not run
``could-not-sign-in``: exit 3, and the block is followed by the command to run from a host terminal. Any other
failed check is the worker's own not-run block, exit 3. The local backend, the only one, is the default.

The entry points the shim dispatches to are ``cmd_start`` and ``cmd_wait``. The gate's pass cache
and state directories are never read or written.
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath

from ..eval_command import local, request
from ..eval_core.loads import LoadError, cached, derive, tree_reader
from ..eval_core.mapping import (CASE_NAME, MAPPING_NAME, MappingError, _q, derived_names, load_mapping, resolve_runner,
                                 valid_corpus_path)


REQUEST_OPTIONS = {
    "--merge-model": "With the mapping's build_session_runs set, run on the merge model, not the push model",
    "--full-bar": "With the mapping's build_session_runs set, run the case's own runs and pass_at",
}


def add_eval_subparser(sub) -> None:
    p = sub.add_parser(
        "eval",
        help="Run named eval cases of a plugin and read their verdicts.",
        description="Run named eval cases of a plugin and read their verdicts.",
    )
    group = p.add_subparsers(dest="eval_command", required=True)

    s = group.add_parser("start", help="Start a request for named cases and return its identifier.",
                         description="Start a request for named cases and return its identifier.")
    s.add_argument("--plugin", required=True, help="Repo-relative plugin root")
    s.add_argument("--case", action="append", required=True, dest="cases", metavar="NAME",
                   help="A case the plugin's eval-gate.json declares (repeatable)")
    s.add_argument("--backend", choices=["local"], default=None, help="Where to run the cases")
    s.add_argument("--repo", default=None, help="Repository (default: the working directory's git top level)")
    s.add_argument("--require-version", default=None, metavar="N",
                   help="Not run (eval-command-too-old) when this eval command's version is below N")
    for option, help_text in REQUEST_OPTIONS.items():
        s.add_argument(option, action="store_true", help=help_text)
    s.set_defaults(func=cmd_start)

    w = group.add_parser("wait", help="Wait for a request and print its verdicts.",
                         description="Wait for a request and print its verdicts.")
    w.add_argument("request_id", metavar="id")
    w.add_argument("--timeout-seconds", type=int, default=local.DEFAULT_WAIT_SECONDS,
                   help=f"Bound on the wait (1..{local.MAX_WAIT_SECONDS}, default {local.DEFAULT_WAIT_SECONDS})")
    w.set_defaults(func=cmd_wait)


def _repo(arg: str | None) -> Path:
    if arg is not None:
        return Path(arg).resolve()
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    except OSError:
        top = None
    if top is None or top.returncode != 0:
        raise request.Refused("not inside a git work tree; pass --repo")
    return Path(top.stdout.strip()).resolve()


def _request_case(mapping, case, args: argparse.Namespace) -> dict:
    """One request case: today's runs, pass_at and runner, unless the mapping sets ``build_session_runs``, which
    caps the runs (the pass bar becomes the capped runs, the mapping's values riding along as ``mapping_runs``
    and ``mapping_pass_at``) and picks the push tier's model, ``--full-bar`` and ``--merge-model`` undoing each."""
    entry = {"case": case.name, "runs": case.runs, "pass_at": case.pass_at, "runner": mapping.runner}
    setting = mapping.runner.get("build_session_runs")
    if setting is None:
        return entry
    entry["runner"] = resolve_runner(mapping.runner, "merge" if args.merge_model else "push", case.needs_merge_model)
    if not args.full_bar and setting < case.runs:
        entry.update(runs=setting, pass_at=setting, mapping_runs=case.runs, mapping_pass_at=case.pass_at)
    return entry


def _plan(args: argparse.Namespace) -> tuple[Path, str, list[dict], dict[str, tuple[str, ...]]]:
    repo = _repo(args.repo)
    root = args.plugin
    if not valid_corpus_path(root) or PurePosixPath(root).is_absolute():
        raise request.Refused(f"plugin root {root!r} must be a repo-relative path without '..'")
    plugin_dir = repo / root
    if not plugin_dir.resolve().is_relative_to(repo):
        raise request.Refused(f"plugin root {root!r} leaves the repo")
    mapping_file = plugin_dir / "evals" / MAPPING_NAME
    if not mapping_file.resolve().is_relative_to(repo):
        raise request.Refused(f"mapping file {MAPPING_NAME!r} leaves the repo")
    try:
        mapping = load_mapping(mapping_file.read_text(), str(mapping_file), plugin_root=plugin_dir,
                               evals_dir=plugin_dir / "evals")
    except (OSError, UnicodeDecodeError) as e:
        raise request.Refused(f"cannot read {mapping_file}: {e}") from e
    except MappingError as e:
        raise request.Refused(f"mapping invalid: {e}") from e
    names = list(dict.fromkeys(args.cases))
    for name in names:
        if not CASE_NAME.match(name) or name not in mapping.cases:
            raise request.Refused(f"case {name!r} is not declared in {mapping_file}")
    paused = [name for name in names if mapping.case_paused(name)]
    if paused:
        raise request.Refused(
            f"evals for {', '.join(repr(n) for n in paused)} in {root} are paused by the operator; nothing was run. "
            "Record the eval as not run in the task or work you are doing and carry on. The operator re-enables "
            f'them by removing "paused": true from {PurePosixPath(root, "evals", MAPPING_NAME)}, or by setting '
            '"paused": false on a case to run it alone')
    read = cached(tree_reader(plugin_dir))
    derived: dict[str, tuple[str, ...]] = {}
    for position, name in enumerate(names, 1):
        case = mapping.cases[name]
        if case.entry is not None:
            try:
                derived[name] = derive(case.entry, case.branches, read).files
            except LoadError as e:
                raise request.Refused(f"case {_q(name, position)}: {e}") from None
    return repo, root, [_request_case(mapping, mapping.cases[n], args) for n in names], derived


def _could_not_sign_in(args: argparse.Namespace) -> int:
    print("the eval runner could not sign in: an agent session's sandbox hides the operator's sign-in; "
          "run eval from a host terminal (outside any agent session)")
    return _host_terminal_command(args)


def _host_terminal_command(args: argparse.Namespace) -> int:
    """Print the paste-ready shim command for the operator, or say the shim is not installed; return 3."""
    shim = request.shim_from_env()
    if not shim:
        shim = request.default_shim()
        if not (shim and os.path.isfile(shim) and os.access(shim, os.X_OK)):
            print("the pinned portage-eval shim is not installed on this host, so there is no command to run; "
                  "run `trailhead update` with `claude` on PATH, then `chezmoi apply` "
                  "and run eval from a host terminal")
            return 3
    words = [shim, "start"]
    if args.require_version is not None:
        words += ["--require-version", str(int(args.require_version))]
    words += ["--plugin", args.plugin]
    words += [flag for flag in REQUEST_OPTIONS if getattr(args, flag.removeprefix("--").replace("-", "_"))]
    for case in args.cases:
        words += ["--case", case]
    if args.repo is not None:
        words += ["--repo", os.path.abspath(args.repo)]
    print(f"run from a host terminal: {' '.join(shlex.quote(w) for w in words)}")
    return 3


def _too_old(required: int) -> int:
    request.print_not_run_block(request.EVAL_COMMAND_TOO_OLD)
    print(f"required version: {required}")
    print(f"this command's version: {request.EVAL_COMMAND_VERSION}")
    print("fix: run `trailhead update`, then start a new session")
    return 3


def cmd_start(args: argparse.Namespace) -> int:
    if args.require_version is not None:
        if not request.REQUIRE_VERSION_PATTERN.match(args.require_version):
            print(f"eval start: --require-version {args.require_version!r} must be 1 to 6 ASCII decimal digits",
                  file=sys.stderr)
            return 2
        required = int(args.require_version)
        if required > request.EVAL_COMMAND_VERSION:
            return _too_old(required)
    try:
        repo, root, cases, derived = _plan(args)
    except request.Refused as e:
        print(f"eval start: {e}", file=sys.stderr)
        return 2
    try:
        request_id = local.start_request(repo=str(repo), plugin_root=root, cases=cases)
    except local.StartFailed as e:
        print(f"eval start: could not start a request: {e}", file=sys.stderr)
        request.print_not_run_block(request.RUNNER_BROKEN, cause=f"could not start a request: {e}")
        return _host_terminal_command(args)
    failed = local.sign_in_check(request_id, local.SIGN_IN_WAIT_SECONDS)
    if failed is not None:
        request.print_not_run_block(failed.get("reason") or request.RUNNER_BROKEN,
                                    next_step=failed.get("next_step"), cause=failed.get("cause"))
        return _could_not_sign_in(args) if failed.get("reason") == request.NOT_SIGNED_IN else 3
    print(f"request: {request_id}")
    print(f"wait: {request.wait_command(request_id)}")
    for name, files in derived.items():
        print(f"derived: {root} {name}: " + derived_names(files))
    return 0


def cmd_wait(args: argparse.Namespace) -> int:
    if not 1 <= args.timeout_seconds <= local.MAX_WAIT_SECONDS:
        print(f"eval wait: --timeout-seconds must be between 1 and {local.MAX_WAIT_SECONDS}",
              file=sys.stderr)
        return 2
    try:
        return local.wait(args.request_id, args.timeout_seconds)
    except request.Refused as e:
        print(f"eval wait: {e}", file=sys.stderr)
        return 2
