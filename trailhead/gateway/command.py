"""``outpost-gateway`` — the sandbox's way to reach Outpost's gateway routes.

Every verb finds the harness this process runs under, reads that session's
gateway credential, and exchanges it for a broker bearer token (kept in memory only).
A session with no credential file yet registers itself first, through the same step the
SessionStart hook runs. A token Outpost refuses as expired is exchanged again once and the
call retried, and so is one Outpost replaced with a newer token. The session key comes only from the
parent process chain: there is no argument or environment variable that names one. Reaching Outpost
has one overall budget (``outpost_http.start_reach_budget``), which starts when the command first
turns to Outpost, not before it has built what it will send; text from Outpost is stripped of control
characters before it reaches the terminal.

``docket workspaces`` prints, as JSON,
where docket's workspaces run on every host, as Outpost last saw them; ``workspace new --group <group> --slug <slug>``
asks Outpost to create that camp workspace (or finds it already there) and prints ``{path, created}`` as JSON.
Exit codes: 0 done, 2 anything that went wrong, including every refusal from Outpost, an
unreachable or silent Outpost, a dropped stream and a usage error.

This command never prints a credential or an access token: it runs outside the sandbox, so
anything it printed would reach the session's transcript.

The secret and token are never printed by this command, logged, written, exported or passed to a
subprocess; an unexpected failure reports its exception type and nothing else.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

from trailhead.gateway import outpost_http, register
from trailhead.gateway.private_file import Unsafe, read_private_file
from trailhead.harness import session_key
from trailhead.outpost_lifecycle import APP as OUTPOST_APP
from trailhead.paths import state_dir

STALE_TOKEN_REASONS = ("credential_expired", "token_replaced")
CANNOT_READ = "Outpost answered with a reply this command cannot read"
# Outpost gives the whole create (`camp new` and its setup) one 480-second deadline; the shim waits longer so
# Outpost's own answer, not a cut connection, ends the wait.
WORKSPACE_NEW_TIMEOUT_SECONDS = 540.0
# Outpost's rules for what it passes to `camp new`; a name outside them is refused here before any request.
GROUP_SHAPE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?")
SLUG_SHAPE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
GROUP_RULE = (
    "group must be a camp group name: lowercase letters, digits and '-', "
    "not starting or ending with '-', and at most 64 characters."
)
SLUG_RULE = (
    "slug must be lowercase letters, digits and '-', "
    "not starting or ending with '-', and at most 63 characters."
)
SANDBOXED = "outpost-gateway is running inside the sandbox; run it on its own, not piped or chained"


class CommandError(Exception):
    """A one-line, human-readable reason the command could not finish."""


def _fail(message: str) -> CommandError:
    return CommandError(f"outpost-gateway: {message}")


_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _clean(text: str) -> str:
    """*text* from Outpost without its C0 and C1 control characters, newline and tab kept, so it cannot drive the
    terminal."""
    return _CONTROL.sub("", text)


def _one_line(text: str) -> str:
    """*text* cleaned and fit for one table cell or field: newlines and tabs become spaces."""
    return _clean(text).replace("\n", " ").replace("\t", " ")


class _NoCredential(Exception):
    """The session has no usable credential file."""


class _OutsideWorkspace(CommandError):
    """The session is not in a camp workspace, so Outpost gave it no gateway."""


def _operator_uid() -> int:
    return os.geteuid()


def _read_credential(key: str) -> tuple[str, str]:
    """The client id and secret in this session's credential file, which must be a regular file the
    operator owns with mode 0600, opened without following a link: anything else is refused before
    the contents are read."""
    path = state_dir(OUTPOST_APP) / "sessions" / key / "gateway-client.json"
    try:
        raw = read_private_file(path, "gateway credential", _operator_uid())
    except FileNotFoundError:
        raise _NoCredential from None
    except Unsafe as unsafe:
        raise _fail(str(unsafe)) from None
    except OSError:
        raise CommandError(SANDBOXED) from None
    try:
        parsed = json.loads(raw)
        client_id, client_secret = parsed["client_id"], parsed["client_secret"]
    except (ValueError, KeyError, TypeError):
        raise _NoCredential from None
    if not isinstance(client_id, str) or not isinstance(client_secret, str):
        raise _NoCredential
    return client_id, client_secret


def _register() -> str:
    """Register this session through the registration step; its key, or the error saying why it is not registered."""
    try:
        return register.register(timeout=None)
    except register.Refused as refusal:
        if refusal.reason == register.OUTPOST_UNREACHABLE:
            raise outpost_http.OutpostUnreachable(outpost_http.socket_path()) from None
        if refusal.reason == register.SOCKET_NOT_REACHABLE:
            raise outpost_http.SocketNotReachable(outpost_http.socket_path()) from None
        if refusal.reason == "not_in_workspace":
            raise _OutsideWorkspace(f"outpost-gateway: {register.NO_GATEWAY_OUTSIDE_WORKSPACE}") from None
        next_step = refusal.message or register.NEXT_STEPS.get(refusal.reason)
        suffix = f": {_clean(next_step)}" if next_step else ""
        raise _fail(f"this session is not registered: {_clean(refusal.reason)}{suffix}") from None


def _credential(key: str) -> tuple[str, str]:
    """The session's client id and secret, registering the session first when it has none."""
    try:
        return _read_credential(key)
    except _NoCredential:
        pass
    key = _register()
    try:
        return _read_credential(key)
    except _NoCredential:
        raise _fail("this session registered but Outpost left it no gateway credential") from None


def gateway_token() -> str:
    """A fresh broker bearer token for this session: its credential read (the session registered first if it has
    none) and exchanged. The one place a credential becomes a token."""
    key = session_key()
    if key is None:
        raise CommandError(SANDBOXED)
    client_id, client_secret = _credential(key)
    try:
        return _exchange(client_id, client_secret)
    except outpost_http.ReplyTimedOut:
        raise outpost_http.OutpostUnreachable(outpost_http.socket_path()) from None


def _exchange(client_id: str, client_secret: str) -> str:
    reply = outpost_http.request(
        "POST",
        "/broker/token",
        headers={"Authorization": outpost_http.basic_auth(client_id, client_secret)},
        form={"grant_type": "client_credentials"},
    )
    token = reply.body.get("access_token")
    if reply.status == 200 and isinstance(token, str) and token:
        return token
    code, description = reply.body.get("error"), reply.body.get("error_description")
    if isinstance(code, str):
        detail = _clean(code)
        if isinstance(description, str) and description:
            reason, separator, message = description.partition(": ")
            detail = f"{_clean(reason)}: {_clean(message)}" if separator else f"{detail}: {_clean(description)}"
        raise _fail(f"Outpost refused the credential: {detail}")
    raise _fail(CANNOT_READ)


class _Gateway:
    """The gateway as one session sees it: a bearer token, replaced once when Outpost refuses it as expired or as
    replaced by a newer one (it keeps only a few live tokens per client)."""

    def __init__(self) -> None:
        outpost_http.start_reach_budget()
        self.token = gateway_token()

    @staticmethod
    def _expired(reply: outpost_http.Reply | None) -> bool:
        return reply is not None and reply.status == 401 and reply.body.get("reason") in STALE_TOKEN_REASONS

    def request(self, method: str, path: str, **kwargs) -> outpost_http.Reply:
        reply = outpost_http.request(method, path, headers=_bearer(self.token), **kwargs)
        if not self._expired(reply):
            outpost_http.reached()
            return reply
        self.token = gateway_token()
        reply = outpost_http.request(method, path, headers=_bearer(self.token), **kwargs)
        outpost_http.reached()
        return reply


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _refusal(reply: outpost_http.Reply) -> CommandError:
    """The error for a non-2xx reply: Outpost's reason and message."""
    reason, message = reply.body.get("reason"), reply.body.get("message")
    if isinstance(reason, str) and reason:
        suffix = f": {_clean(message)}" if isinstance(message, str) and message else ""
        return _fail(f"{_clean(reason)}{suffix}")
    return _fail(CANNOT_READ)


def _docket_workspaces() -> int:
    reply = _Gateway().request("GET", "/gateway/docket/workspaces")
    if reply.status != 200:
        raise _refusal(reply)
    if not isinstance(reply.body.get("available"), bool):
        raise _fail(CANNOT_READ)
    print(_clean(json.dumps(reply.body)))
    return 0


def _workspace_new(group: str, slug: str) -> int:
    if not GROUP_SHAPE.fullmatch(group):
        raise _fail(GROUP_RULE)
    if not SLUG_SHAPE.fullmatch(slug):
        raise _fail(SLUG_RULE)
    camp_new = f"! camp new {slug} --group {group}"
    try:
        gateway = _Gateway()
    except _OutsideWorkspace:
        raise _fail("workspace new runs only inside a camp workspace; this session is not in one") from None
    try:
        reply = gateway.request(
            "POST",
            "/gateway/workspaces",
            json_body={"group": group, "slug": slug},
            timeout=WORKSPACE_NEW_TIMEOUT_SECONDS,
        )
    except outpost_http.ReplyTimedOut:
        raise _fail(
            "Outpost did not answer in time; the workspace may still be being created, "
            f"so check with `docket` before running `{camp_new}`"
        ) from None
    if reply.status == 404:
        raise _fail(f"this Outpost is too old to create workspaces; update it, or run `{camp_new}`")
    if reply.status != 200:
        refusal = _refusal(reply)
        path = reply.body.get("path")
        if reply.body.get("workspace_exists") is True and isinstance(path, str) and path:
            raise CommandError(f"{refusal} path: {_clean(path)}")
        raise refusal
    path, created = reply.body.get("path"), reply.body.get("created")
    if not isinstance(path, str) or not path or not isinstance(created, bool):
        raise _fail(CANNOT_READ)
    print(_clean(json.dumps({"path": path, "created": created})))
    return 0


def _parser() -> argparse.ArgumentParser:
    shim = state_dir("trailhead") / "bin" / "outpost-gateway"
    parser = argparse.ArgumentParser(
        prog="outpost-gateway",
        description="Reach Outpost's gateway from inside a sandboxed session. Run it on its own, not piped or chained.",
        epilog="commands:\n"
        "  docket workspaces                     print where docket's workspaces run, as Outpost last saw them "
        "(JSON)\n"
        "  workspace new --group <group> --slug <slug>   create the workspace, or find it already there; prints "
        "{path, created} (JSON)\n\n"
        f"run it as: {shim} docket workspaces",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="group", required=True)
    docket = sub.add_parser("docket", help="the docket's view of workspaces on other hosts").add_subparsers(
        dest="action", required=True
    )
    docket.add_parser("workspaces", help="print Outpost's cached workspace state as JSON")
    workspace = sub.add_parser("workspace", help="camp workspaces of this session's account").add_subparsers(
        dest="action", required=True
    )
    new = workspace.add_parser("new", help="create the workspace <slug> in <group>, or find it already there")
    new.add_argument("--group", dest="group_name", required=True)
    new.add_argument("--slug", required=True)
    return parser


def _dispatch(args: argparse.Namespace) -> int:
    if args.group == "docket":
        return _docket_workspaces()
    if args.group == "workspace":
        return _workspace_new(args.group_name, args.slug)
    raise AssertionError(args.group)


def _report(err: Exception) -> None:
    if isinstance(err, CommandError):
        print(err, file=sys.stderr)
    elif isinstance(err, (outpost_http.OutpostUnreachable, outpost_http.SocketNotReachable)):
        print(_fail(err.message), file=sys.stderr)
    else:
        print(f"outpost-gateway: unexpected failure ({type(err).__name__})", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        return _dispatch(args)
    except Exception as err:  # noqa: BLE001 — a traceback must never carry credential material
        _report(err)
        return 2
    finally:
        outpost_http.reached()

