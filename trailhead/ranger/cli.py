"""ranger — the per-account hub CLI. Errors print ``ranger: <message>`` on stderr."""

from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
from dataclasses import dataclass
import os
import re
import shutil
import sys

from trailhead.launch_profile import LaunchProfileError, hub_config_path, validate_account
from trailhead.paths import PathResolutionError
from trailhead.ranger.forge_identity import (
    PURPOSE_BUILD,
    PURPOSE_MERGE,
    PURPOSES,
    ForgeIdentity,
    ForgeIdentityAbsent,
    ForgeIdentityError,
    identity_runner,
    launch_runner,
    read_forge_identity,
    read_launch_identity,
    read_merge_identity,
    write_forge_identity,
)
from trailhead.ranger.config import (
    DEFAULT_LAUNCH_ACCOUNT,
    HubConfig,
    HubConfigError,
    camp_declared_launch_accounts,
    expand_home,
    list_hub_accounts,
    read_hub_config,
    write_hub_config,
)
from trailhead.ranger import outpost_client
from trailhead.ranger.holds import HOLD_CODES, HoldCheckError, check_pull_request, read_plan
from trailhead.ranger.merge import MERGE_REFUSED, MergeConfigError, MergeResult, group_release, merge_pull_request
from trailhead.ranger.outpost_client import OutpostRefusal
from trailhead.vcs import runner as rp
from trailhead.vcs.untrusted import wrap_untrusted
from trailhead.vcs.github import ForgeReadError, merge_identity_refusal, validate_commit_sha


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        print(f"ranger: {message}", file=sys.stderr)
        raise SystemExit(2)


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="ranger", description="Per-account hub CLI.")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    setup = sub.add_parser("setup", help="Configure a hub for an account (once per account).")
    setup.add_argument("--account", required=True, help="Account short name.")
    setup.add_argument(
        "--launch-account",
        required=True,
        help="Camp launch account the hub runs under: 'default' or an absolute or ~-prefixed path.",
    )
    setup.add_argument("--name", required=True, help="Hub name.")
    start = sub.add_parser("start", help="Start the account's hub through Outpost and attach to it.")
    start.add_argument("--account", help="Account short name (optional when one hub is configured).")
    identity = sub.add_parser("forge-identity", help="Store the account's forge bot identity.")
    identity_sub = identity.add_subparsers(dest="identity_command", required=True, parser_class=_Parser)
    identity_set = identity_sub.add_parser("set", help="Store the bot's login and its token (read from stdin).")
    identity_set.add_argument("--account", required=True, help="Account short name.")
    identity_set.add_argument("--login", required=True, help="The identity's forge login.")
    identity_set.add_argument(
        "--purpose",
        choices=PURPOSES,
        default=PURPOSE_BUILD,
        help="Which slot to store: the build bot or the hub's merge identity.",
    )
    identity_set.add_argument(
        "--operator-login", help="The operator's own forge login (merge purpose only; required there)."
    )
    identity_set.add_argument(
        "--repo",
        action="append",
        default=[],
        metavar="PATH",
        help="A driven repository checkout the merge identity is probed against; repeatable (merge purpose only).",
    )
    check = sub.add_parser("merge-check", help="Report the hold conditions on a pull request, as the merge identity.")
    check.add_argument("--account", required=True, help="Account short name.")
    check.add_argument("--task", required=True, help="The slice parent task whose child tasks' Files define the plan.")
    check.add_argument("--repo", required=True, type=_repo, help="The forge repository, owner/name.")
    check.add_argument("--pr", required=True, type=_pull_number, help="The pull request number.")
    check.add_argument("--vault", help="The vault holding the task (default: lore's own search).")
    check.add_argument("--json", action="store_true", required=True, help="Print the check as JSON.")
    merge = sub.add_parser(
        "merge",
        help=(
            "Merge a hold-free pull request as the merge identity, pinned to its checked head "
            "(exit 0 merged, 3 refused)."
        ),
    )
    merge.add_argument("--account", required=True, help="Account short name.")
    merge.add_argument(
        "--group", required=True, help="The camp group whose [release] sets auto_merge and merge_method."
    )
    merge.add_argument("--task", required=True, help="The slice parent task whose child tasks' Files define the plan.")
    merge.add_argument("--repo", required=True, type=_repo, help="The forge repository, owner/name.")
    merge.add_argument("--pr", required=True, type=_pull_number, help="The pull request number.")
    merge.add_argument("--vault", help="The vault holding the task (default: lore's own search).")
    merge.add_argument(
        "--override",
        action="append",
        default=[],
        choices=HOLD_CODES,
        metavar="CODE",
        help="A hold code the operator overrode; repeatable. Needs --override-head.",
    )
    merge.add_argument("--override-head", help="The head commit the operator's override was given against.")
    return parser


def _repo(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value) or any(
        set(part) == {"."} for part in value.split("/")
    ):
        raise argparse.ArgumentTypeError(f"{value!r} is not an owner/name repository")
    return value


def _pull_number(value: str) -> int:
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError(f"{value!r} is not a pull request number")
    return int(value)


def _probe_merge_identity(args: argparse.Namespace, token: str, env: dict[str, str], runner) -> None:
    """Refuse, before anything is stored, a merge identity that is over-privileged on any driven repository."""
    identity = ForgeIdentity(login=args.login, token=token)
    refusals = []
    with identity_runner(identity, env=env, runner=runner) as run_as_merger:
        for repo in args.repo:
            try:
                refusal = merge_identity_refusal(repo, runner=run_as_merger)
            except ForgeReadError as exc:
                refusal = (repo, f"could not tell its role: {exc}")
            if refusal is not None:
                refusals.append(refusal)
    if refusals:
        raise ForgeIdentityError(
            "refusing the merge identity: " + "; ".join(f"{repo}: {reason}" for repo, reason in refusals)
        )


def _forge_identity_set(args: argparse.Namespace, env: dict[str, str], stdin, runner) -> int:
    validate_account(args.account)
    token = stdin.read().strip()
    if args.purpose == PURPOSE_MERGE:
        if not args.operator_login:
            raise ForgeIdentityError("a merge identity needs --operator-login, the operator's own forge login")
        if not args.repo:
            raise ForgeIdentityError(
                "a merge identity is probed before it is stored; name each driven repository with --repo"
            )
        if token:
            _probe_merge_identity(args, token, env, runner)
    elif args.operator_login or args.repo:
        raise ForgeIdentityError("--operator-login and --repo belong to --purpose merge")
    write_forge_identity(
        args.account, args.login, token, env=env, purpose=args.purpose, operator_login=args.operator_login
    )
    print(f"stored the {args.purpose} forge identity {args.login!r} for account {args.account!r}")
    return 0


@dataclass(frozen=True)
class _Merger:
    """Who the hub merges as: the logins, the build bot's login, a runner that authenticates as the merge "
    "identity, and any secret to scrub."""

    identity: object
    bot_login: str | None
    runner: object
    secret: str | None

    def scrub(self, text: str) -> str:
        return text.replace(self.secret, "***") if self.secret else text

    def forge_error(self, exc: Exception) -> HoldCheckError:
        """The error to print for a failed read or merge: the forge's text scrubbed of the token and fenced as "
        "untrusted."""
        return HoldCheckError(wrap_untrusted(self.scrub(str(exc)), source="forge-error"))


@contextmanager
def _merger(account: str, env: dict[str, str], runner):
    """The merge identity: the hub launch's gh config directory when GH_CONFIG_DIR holds its identity.json,
    else the token store.

    Inside the hub the store is unreadable, so the logins come from identity.json and gh takes the token
    from the launch's own config; ranger never reads that token.
    """
    logins = read_launch_identity(env)
    if logins is not None:
        with launch_runner(env=env, runner=runner) as run_as_merger:
            yield _Merger(logins, logins.build_login, run_as_merger, None)
        return
    identity = read_merge_identity(account, env=env)
    try:
        bot_login = read_forge_identity(account, env=env).login
    except ForgeIdentityAbsent:
        bot_login = None
    with identity_runner(identity, env=env, runner=runner) as run_as_merger:
        yield _Merger(identity, bot_login, run_as_merger, identity.token)


def _merge_check(args: argparse.Namespace, env: dict[str, str], runner, plan_reader) -> int:
    validate_account(args.account)
    with _merger(args.account, env, runner) as merger:
        plan = plan_reader(args.task, args.vault, env)
        try:
            result = check_pull_request(
                args.repo,
                args.pr,
                plan=plan,
                identity=merger.identity,
                bot_login=merger.bot_login,
                runner=merger.runner,
            )
        except (ForgeReadError, HoldCheckError) as exc:
            raise merger.forge_error(exc) from None
    print(json.dumps(result.as_json()))
    return 0


def _merge(args: argparse.Namespace, env: dict[str, str], runner, plan_reader) -> int:
    validate_account(args.account)
    if args.override and not args.override_head:
        raise HoldCheckError("--override needs --override-head, the head commit the override was given against")
    if args.override_head:
        try:
            validate_commit_sha(args.override_head)
        except Exception as exc:
            raise HoldCheckError(f"--override-head: {exc}") from None
    try:
        group_toml = group_release(args.group, env)
    except ValueError as exc:
        raise HoldCheckError(str(exc)) from None
    with _merger(args.account, env, runner) as merger:

        def check():
            plan = plan_reader(args.task, args.vault, env)
            return check_pull_request(
                args.repo,
                args.pr,
                plan=plan,
                identity=merger.identity,
                bot_login=merger.bot_login,
                runner=merger.runner,
            )

        try:
            result = merge_pull_request(
                args.repo,
                args.pr,
                group_toml=group_toml,
                check=check,
                overrides=frozenset(args.override),
                override_head=args.override_head,
                runner=merger.runner,
            )
        except MergeConfigError as exc:
            print(json.dumps(MergeResult(False, codes=[MERGE_REFUSED], reason=str(exc)).as_json()))
            return 1
        except (ForgeReadError, HoldCheckError) as exc:
            raise merger.forge_error(exc) from None
    print(merger.scrub(json.dumps(result.as_json())))
    return 0 if result.merged else 3


def _setup(args: argparse.Namespace, env: dict[str, str]) -> int:
    config = HubConfig(name=args.name, account=args.account, launch_account=args.launch_account)
    wrote = write_hub_config(config, env=env)
    path = hub_config_path(config.account, env=env)
    if config.launch_account != DEFAULT_LAUNCH_ACCOUNT:
        declared = camp_declared_launch_accounts(env=env)
        if expand_home(config.launch_account, env.get("HOME", "")) not in declared:
            print(
                f"ranger: warning: no camp group declares launch account "
                f"{config.launch_account!r}; the hub will still be configured with it",
                file=sys.stderr,
            )
    print(f"{'configured' if wrote else 'already configured'} hub {config.name!r} ({path})")
    return 0


def _select_account(args: argparse.Namespace, env: dict[str, str]) -> str:
    if args.account:
        return validate_account(args.account)
    accounts = list_hub_accounts(env=env)
    if not accounts:
        raise OutpostRefusal("no hub is configured; run `ranger setup` first")
    if len(accounts) > 1:
        raise OutpostRefusal("more than one hub is configured; name one with --account: " + ", ".join(accounts))
    return accounts[0]


def _start(
    args: argparse.Namespace,
    env: dict[str, str],
    *,
    port: int,
    request_timeout: float,
    exec_fn,
) -> int:
    account = _select_account(args, env)
    config = read_hub_config(account, env=env)
    if not outpost_client.outpost_answering(port):
        raise OutpostRefusal("Outpost is not running; start it with `trailhead outpost start`")
    if shutil.which("tmux", path=env.get("PATH", "")) is None:
        raise OutpostRefusal("tmux is not installed or not on PATH; ranger attaches to the hub through tmux")
    credential = outpost_client.read_operator_credential(env)
    outpost_client.start_hub(account, credential, env=env, timeout=request_timeout)
    nested = "TMUX" in env
    detach = "detach the inner tmux with the prefix twice, then d" if nested else "detach with the tmux prefix, then d"
    print(f"attaching to hub {config.name!r} (hub-{account}); {detach} (the hub keeps running)")
    sys.stdout.flush()
    exec_env = {k: v for k, v in env.items() if k != "TMUX"}
    exec_fn(outpost_client.tmux_attach_argv(account), exec_env)
    return 0


def _exec(argv: list[str], env: dict[str, str]) -> None:
    os.execvpe(argv[0], argv, env)


def main(
    argv: list[str] | None = None,
    *,
    env: dict[str, str] | None = None,
    port: int = outpost_client.DAEMON_PORT,
    request_timeout: float = outpost_client.START_TIMEOUT_SECONDS,
    exec_fn=_exec,
    stdin=None,
    runner: rp.Runner | None = None,
    plan_reader=read_plan,
) -> int:
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    environ = env if env is not None else dict(os.environ)
    try:
        if args.command == "setup":
            return _setup(args, environ)
        if args.command == "forge-identity":
            return _forge_identity_set(args, environ, stdin if stdin is not None else sys.stdin, runner)
        if args.command == "merge-check":
            return _merge_check(args, environ, runner, plan_reader)
        if args.command == "merge":
            return _merge(args, environ, runner, plan_reader)
        if args.command == "start":
            return _start(args, environ, port=port, request_timeout=request_timeout, exec_fn=exec_fn)
    except (
        OutpostRefusal,
        HoldCheckError,
        ForgeIdentityError,
        HubConfigError,
        LaunchProfileError,
        PathResolutionError,
    ) as exc:
        print(f"ranger: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
