"""`camp stop`'s engine, the closed outcome type it reports through, and the
pure classification that builds its preview.

:class:`StopOutcome` mirrors :class:`~camp.launch.door.DoorOutcome`: a frozen
dataclass base that is never returned itself, with one member per outcome.
Everything but :func:`stop_workspace` is pure — only that one function does
I/O, and it does it through the injected `tmux` seam and `emit` sink.

Seven members: two successes — :class:`Stopped` (killed and confirmed gone)
and :class:`NotRunning` (nothing to do) — and five failures —
:class:`StillPresent` (killed, but the backend still answers), and the
refusals :class:`RefusedNoWorkspace`, :class:`RefusedTmuxUnanswered`,
:class:`RefusedCmuxUnsettled` and :class:`RefusedInsideSession` (the last
two only from :func:`stop_cmux_session`, the engine for a session that is a
cmux row). Every member
carries `slug`, `group`, `tmux_session`, and a :class:`StopPreview`, even
where the preview is empty (`NotRunning` and the refusals never reach the
point where there is anything to preview) — a uniform shape lets the
renderings and `exit_status` key on type alone, the way `door.py` does.

Classification by exclusion, not by name
-----------------------------------------
`classify` decides each window's `kind` by testing whether its live
foreground command is a shell, never by matching the command against a
conversation process name. The assumption-prover measured (2026-09-21,
tmux 3.7c) that a live conversation's foreground command is the installed
harness *version string* (`2.1.278` today, a different one after every
update) and an older, still-live session can report plain `claude` — so a
positive match would go stale on the next update and report a live
conversation as exited, which is the unsafe direction for a preview whose
whole job is to show the operator what a kill is about to cost. Exclusion
fails safe: a recorded conversation whose window is running anything other
than a shell is shown as live, so the operator sees it even if camp does
not recognise the process name.

Three renderings, all pure functions of a :class:`StopOutcome`:

- :func:`preview_lines` and :func:`outcome_line` — the human lines `camp
  stop` prints on stdout, for `Stopped`, `NotRunning`, and `StillPresent`
  (a refusal's message is composed by the code that constructs it, exactly
  as `door.render_human` leaves a refusal's message to its constructor).
  `stop_workspace` emits the preview — a count line, then one indented line
  per window — before the kill, and the CLI prints the outcome line after
  it; `NotRunning` has only its one line, since there is nothing to
  preview. Composed and escaped line by line through
  :func:`~camp.launch.recovery.printable_path`, never a chosen subset of a
  line's fields, so a control character in a window's name cannot inject a
  line the preview never showed — see
  `lesson/escape-the-composed-output-line-not-a-chosen-subset-of-its-fields`.
- :func:`render_json` — the `--json` object, for the same three members.
  Carries the preview as `windows` (count), `live_conversations` (ids),
  `exited_conversations` (ids), `foreground` (names), `reconciled`, and
  `listed`; when the listing did not answer, every window field is null.
- :func:`exit_status` — `0` for `Stopped` and `NotRunning`, `1` for
  `StillPresent` and every refusal, keyed by exact type like `door.py`'s
  own table, so a member added without an entry raises instead of silently
  reporting success.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, Sequence

from .cmux_leftovers import leftovers_path, read_leftovers, write_leftovers
from .naming import workspace_session_name
from .recovery import printable_path
from .stop import POLL_INTERVAL_SECONDS, POLL_TIMEOUT_SECONDS, poll_for_absence
from .tmux import WindowListing
from .window_reconcile import Reconciled, reconcile_workspace_record, render_reconcile_lines
from .workspace_processes import CallerPlaceUnknown, ProcessTableUnreadable


@dataclass(frozen=True)
class PreviewRow:
    """One live tmux window, classified for the stop preview.

    `conversation_id` is set only for the two conversation kinds; a
    `foreground` or `idle` row carries `None`, since neither corresponds to
    a recorded conversation. `kind` is one of `live-conversation`,
    `exited-conversation`, `foreground`, `idle`. `command` is the window's
    foreground command as tmux reported it — the process a `foreground` row
    names as what the operator would lose.
    """

    window_id: str
    name: str
    conversation_id: str | None
    kind: str
    command: str


@dataclass(frozen=True)
class StopPreview:
    """What a stop is about to cost: every live window, classified.

    `reconciled` and `reconcile_note` are not set by `classify` — they
    describe whether the *record* was corrected against tmux before the
    preview was built, which `classify` has no way to know from a window
    list alone. The engine that reconciles then classifies sets them via
    `dataclasses.replace`.

    `listed` is `False` only when the preview's own `list_windows` call (a
    FRESH one, taken after reconciliation) came back `UNANSWERED` or `None`
    — tmux could not say what is in the session, as distinct from "nothing
    is in the session". `windows` is empty either way, so a renderer must
    check `listed`, never bare emptiness, to tell "no windows" apart from
    "could not tell".
    """

    windows: tuple[PreviewRow, ...] = ()
    reconciled: bool = False
    reconcile_note: str | None = None
    listed: bool = True


@dataclass(frozen=True)
class StopOutcome:
    """Base of the closed set of outcomes `stop_workspace` can report. Never returned itself."""


@dataclass(frozen=True)
class Stopped(StopOutcome):
    """The session was killed and tmux confirms it is gone."""

    slug: str
    group: str
    tmux_session: str
    preview: StopPreview


@dataclass(frozen=True)
class NotRunning(StopOutcome):
    """The workspace had no running session; nothing to do."""

    slug: str
    group: str
    tmux_session: str
    preview: StopPreview = field(default_factory=StopPreview)


@dataclass(frozen=True)
class StillPresent(StopOutcome):
    """The kill was issued and, after the poll, the session's backend still
    reports it: `backend` is `"tmux"` or `"cmux"` (whose row name
    `tmux_session` then carries)."""

    slug: str
    group: str
    tmux_session: str
    preview: StopPreview
    backend: str = "tmux"


@dataclass(frozen=True)
class RefusedNoWorkspace(StopOutcome):
    """The given slug names no workspace in the resolved group."""

    slug: str
    group: str
    tmux_session: str
    preview: StopPreview = field(default_factory=StopPreview)


@dataclass(frozen=True)
class RefusedTmuxUnanswered(StopOutcome):
    """tmux did not answer, so the outcome cannot be determined."""

    slug: str
    group: str
    tmux_session: str
    preview: StopPreview = field(default_factory=StopPreview)


@dataclass(frozen=True)
class RefusedCmuxUnsettled(StopOutcome):
    """cmux could not settle the stop, for `reason`: it did not answer,
    more than one row carries the session's name, the row's terminals could
    not be read or did not all end, or camp could not tell whether it runs in
    one of them. `tmux_session` carries the row name."""

    slug: str
    group: str
    tmux_session: str
    preview: StopPreview = field(default_factory=StopPreview)
    reason: str = ""
    #: What the operator can do next, true only while the workspace exists.
    next_step: str = ""
    #: Set when nothing was closed because camp could not tell whether it runs
    #: inside: the session as it would be closed from inside, every terminal
    #: counted as possibly the caller's.
    maybe_inside: RefusedInsideSession | None = None


@dataclass(frozen=True)
class RefusedInsideSession(StopOutcome):
    """The caller runs in one of the cmux row's own terminals: closing the
    row would end camp partway through ending the row's terminals.
    `tmux_session` carries the row name, `terminals` every terminal the stop
    would have ended, and `own_terminals` those of them the caller runs in."""

    slug: str
    group: str
    tmux_session: str
    preview: StopPreview = field(default_factory=StopPreview)
    terminals: tuple[str, ...] = ()
    own_terminals: tuple[str, ...] = ()


#: The common shell basenames camp treats as an idle shell, regardless of
#: environment. `$SHELL`'s basename joins this set in `default_shell_names`
#: — read through an injected mapping, never `os.environ` directly, so a
#: test can vary it without touching the process environment.
_COMMON_SHELL_BASENAMES = frozenset({"sh", "bash", "zsh", "fish", "dash", "ksh", "tcsh", "csh"})


def default_shell_names(env: Mapping[str, str]) -> frozenset[str]:
    """The default `shell_names` set: the common shells plus the basename
    of `$SHELL` in *env*, when set."""
    names = set(_COMMON_SHELL_BASENAMES)
    shell = env.get("SHELL")
    if shell:
        names.add(os.path.basename(shell))
    return frozenset(names)


#: The module's default `shell_names`, computed once from the real process
#: environment at import time. Callers that need a test-controlled set call
#: `default_shell_names` directly with their own mapping.
DEFAULT_SHELL_NAMES: frozenset[str] = default_shell_names(os.environ)


def classify(live_windows, entries, shell_names) -> StopPreview:
    """Classify every live window against the recorded entries, by
    exclusion against *shell_names* — never by a positive match on a
    conversation process name (see module docstring).

    A window whose recorded entry carries a conversation id and whose
    foreground command is not in *shell_names* is `live-conversation`; the
    same entry at a shell is `exited-conversation`. A window with no
    conversation id (no entry at all, or an entry with none) whose
    foreground command is not in *shell_names* is `foreground`; the rest
    are `idle`. Only tmux's live windows produce rows — a recorded entry
    whose window is no longer live is reconciliation's business, not the
    preview's.
    """
    entries_by_id = {entry.window_id: entry for entry in entries}
    rows = []
    for window in live_windows:
        entry = entries_by_id.get(window.window_id)
        has_conversation = entry is not None and entry.conversation_id is not None
        is_shell = window.current_command in shell_names
        if has_conversation:
            kind = "exited-conversation" if is_shell else "live-conversation"
            conversation_id = entry.conversation_id
        else:
            kind = "idle" if is_shell else "foreground"
            conversation_id = None
        rows.append(
            PreviewRow(
                window_id=window.window_id,
                name=window.name,
                conversation_id=conversation_id,
                kind=kind,
                command=window.current_command,
            )
        )
    return StopPreview(windows=tuple(rows))


#: The word each renderable member renders as, both in the human line and
#: as the JSON `outcome` field. Keyed by exact type, matched in
#: `_render_word`. A refusal has no entry: its message is composed by the
#: code that constructs it, exactly as `door.render_human` treats a refusal.
_OUTCOME_WORD: dict[type, str] = {
    Stopped: "stopped",
    NotRunning: "not-running",
    StillPresent: "still-present",
}


def _render_word(outcome: StopOutcome) -> str:
    word = _OUTCOME_WORD.get(type(outcome))
    if word is None:
        raise TypeError(
            f"{type(outcome).__name__} has no human/JSON rendering — only "
            "Stopped, NotRunning, and StillPresent render; a refusal's "
            "message is composed by the code that constructs it."
        )
    return word


def _row_line(row: PreviewRow) -> str:
    head = f'  {row.window_id} "{row.name}"'
    if row.kind == "live-conversation":
        return f"{head}  conversation {row.conversation_id}  live"
    if row.kind == "exited-conversation":
        return f"{head}  conversation {row.conversation_id}  exited"
    if row.kind == "foreground":
        return f"{head}  foreground: {row.command}"
    return head  # idle: a window at an idle shell shows neither


def preview_lines(tmux_session: str, preview: StopPreview) -> list[str]:
    """The count line, then one indented line per window — the body every
    rendering of a non-empty preview shares. When `preview.listed` is
    `False`, the single "could not list" line replaces the count line and
    rows entirely: "could not tell" must never print as "0 windows".

    Escaped whole through `printable_path`, line by line: see this module's
    docstring. `stop_workspace` hands these lines to `emit` before the kill —
    see that function's docstring for why the preview is emitted before
    anything is killed — and the unlisted case goes through here too, so
    the engine never composes a line of its own.
    """
    if not preview.listed:
        return [printable_path(f"camp: could not list the windows of {tmux_session}; stopping without a preview")]
    count = len(preview.windows)
    noun = "window" if count == 1 else "windows"
    lines = [printable_path(f"stopping {tmux_session}: {count} {noun}")]
    lines.extend(printable_path(_row_line(row)) for row in preview.windows)
    return lines


def outcome_line(outcome: StopOutcome) -> str:
    """The one line `camp stop` prints after the preview: `not running
    <session>` for `NotRunning`, `stopped <session>` for `Stopped`, or the
    still-present message naming the manual next step for `StillPresent`.

    `cli/stop.py` prints exactly this line after the preview `stop_workspace`
    already emitted before the kill.
    """
    _render_word(outcome)  # raises for a refusal; message composed elsewhere

    if isinstance(outcome, NotRunning):
        return printable_path(f"not running {outcome.tmux_session}")
    if isinstance(outcome, Stopped):
        return printable_path(f"stopped {outcome.tmux_session}")
    # StillPresent
    if outcome.backend == "cmux":
        return printable_path(
            f"camp stop: cmux row {outcome.tmux_session} is still present after closing it; "
            "run camp stop again, or close the row in the cmux app"
        )
    return printable_path(
        f"camp stop: {outcome.tmux_session} is still present after kill-session; "
        f"run camp stop again, or kill it in tmux with tmux kill-session -t ={outcome.tmux_session}"
    )


def render_json(outcome: StopOutcome) -> dict:
    """The `--json` object for *outcome* (`Stopped`, `NotRunning`, or `StillPresent`)."""
    word = _render_word(outcome)
    preview = outcome.preview
    if preview.listed:
        live_conversations = [r.conversation_id for r in preview.windows if r.kind == "live-conversation"]
        exited_conversations = [r.conversation_id for r in preview.windows if r.kind == "exited-conversation"]
        foreground = [r.name for r in preview.windows if r.kind == "foreground"]
    else:
        # "Could not tell" is never read as "nothing was live": every
        # window field is null, not empty, when the listing did not answer.
        live_conversations = exited_conversations = foreground = None
    return {
        "ok": word in ("stopped", "not-running"),
        "outcome": word,
        "slug": outcome.slug,
        "group": outcome.group,
        "tmux_session": outcome.tmux_session,
        "windows": len(preview.windows) if preview.listed else None,
        "live_conversations": live_conversations,
        "exited_conversations": exited_conversations,
        "foreground": foreground,
        "reconciled": preview.reconciled,
        "listed": preview.listed,
    }


#: Exit status per exact member type. Looked up by `type(outcome)`, never by
#: `isinstance` or a permissive default, so a `StopOutcome` subclass added
#: without an entry here raises `KeyError` instead of silently reporting
#: success or failure it was never told to.
_EXIT_STATUS: dict[type, int] = {
    Stopped: 0,
    NotRunning: 0,
    StillPresent: 1,
    RefusedNoWorkspace: 1,
    RefusedTmuxUnanswered: 1,
    RefusedCmuxUnsettled: 1,
    RefusedInsideSession: 1,
}


def exit_status(outcome: StopOutcome) -> int:
    """The process exit status for *outcome*: 0 for stopped/not-running, 1 otherwise."""
    return _EXIT_STATUS[type(outcome)]


def stop_workspace(
    group: str,
    slug: str,
    workspace_dir: Path,
    *,
    tmux: Any,
    poll_timeout: float = POLL_TIMEOUT_SECONDS,
    poll_interval: float = POLL_INTERVAL_SECONDS,
    emit: Callable[[str], None],
    shell_names: frozenset[str] = DEFAULT_SHELL_NAMES,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> StopOutcome:
    """`camp stop`'s engine: resolve the session name, reconcile, preview,
    kill, and check — see this module's docstring and
    `docs/design/the-record-stays-true-reconciliation-and-stopping.md`'s
    "Stopping states its cost, then pays it, then checks".

    In order: `has_session` decides `RefusedTmuxUnanswered` (tmux did not
    answer) or `NotRunning` (no session; the record is never touched — there
    is no tmux to reconcile it against) before anything else runs. A running
    session is reconciled under the workspace lock
    (`reconcile_workspace_record`) — its change lines, or a corrupt record's
    not-reconciled note, handed to *emit* one line at a time. A FRESH
    `list_windows` call — never the reconciliation's own internal listing —
    is then classified against the (possibly corrected) entries into a
    `StopPreview`, whose lines (`preview_lines`) are handed to *emit* too,
    before `tmux.kill_session` is ever called: a caller streaming *emit*
    straight to a terminal sees exactly what a kill is about to cost before
    it happens, matching the design doc's transcripts. Only then is the
    session killed and `poll_for_absence` polled to confirm it is gone.

    The record is written at most once, during reconciliation, and never
    again — a stop that ends in `StillPresent` or `RefusedTmuxUnanswered`
    (mid-poll) leaves the reconciled record exactly as reconciled, and the
    workspace is exactly as resurrectable as it was before the stop.

    A corrupt record cannot be classified against any entries — reconciling
    it returns none, so the preview is built as though camp knew nothing
    recorded, which is the truth: the kill still proceeds (see the design
    doc's "the stop proceeds, because the record was already lost before the
    stop was asked for").

    A listing that answers `None` or `UNANSWERED` at the (post-reconcile)
    preview step — the session raced away between the two tmux calls, a
    vanishingly narrow window — prints no count line, since "could not tell"
    is never read as "no windows", and says instead that the windows could
    not be listed. The stop still proceeds: the kill is of the whole session
    regardless of what is inside it, and a preview is a courtesy, not a
    precondition.
    """
    session_name = workspace_session_name(group, slug)

    present = tmux.has_session(session_name)
    if present is None:
        return RefusedTmuxUnanswered(slug=slug, group=group, tmux_session=session_name)
    if not present:
        return NotRunning(slug=slug, group=group, tmux_session=session_name)

    reconcile_outcome = reconcile_workspace_record(workspace_dir, session_name, tmux)
    for line in render_reconcile_lines(reconcile_outcome):
        emit(line)
    if isinstance(reconcile_outcome, Reconciled):
        entries = reconcile_outcome.entries
        reconciled = True
        reconcile_note = None
    else:
        entries = ()
        reconciled = False
        reconcile_note = reconcile_outcome.reason

    listing = tmux.list_windows(session_name)
    if isinstance(listing, WindowListing) and listing.dropped == 0:
        preview = replace(
            classify(listing.windows, entries, shell_names),
            reconciled=reconciled,
            reconcile_note=reconcile_note,
        )
        for line in preview_lines(session_name, preview):
            emit(line)
    else:
        # "Could not tell" is never read as "no windows", and a listing with
        # rows camp could not read is a partial view, not a count: no count
        # line, one line saying so, and the kill the operator asked for
        # proceeds.
        preview = StopPreview(windows=(), reconciled=reconciled, reconcile_note=reconcile_note, listed=False)
        for line in preview_lines(session_name, preview):
            emit(line)

    tmux.kill_session(session_name)

    result = poll_for_absence(
        tmux,
        session_name,
        sleep=sleep,
        monotonic=monotonic,
        poll_timeout=poll_timeout,
        poll_interval=poll_interval,
    )
    if result is None:
        return RefusedTmuxUnanswered(slug=slug, group=group, tmux_session=session_name, preview=preview)
    if result:
        return Stopped(slug=slug, group=group, tmux_session=session_name, preview=preview)
    return StillPresent(slug=slug, group=group, tmux_session=session_name, preview=preview)


def stop_cmux_session(
    group: str,
    slug: str,
    row: str,
    *,
    workspace_dir: Path,
    cmux: Any,
    caller_terminal: str | None,
    caller_lineage: Callable[[], Collection[int]],
    poll_timeout: float = POLL_TIMEOUT_SECONDS,
    poll_interval: float = POLL_INTERVAL_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> StopOutcome:
    """`camp stop`'s engine for a session that is a cmux row named *row*:
    close the row, end its terminals, and confirm all of them are gone.

    The row is found once, by exactly its name (the cmux seam's ``find``),
    and everything after acts on that one row's id: a row whose name only
    resembles it — another workspace's — is never closed, and two rows
    carrying the name are refused rather than one picked. The terminals to end
    are the row's, read once, and any an earlier stop left running
    (:mod:`camp.launch.cmux_leftovers`); the same list decides whether the
    caller is inside. It is recorded before the row is closed, and the record
    is dropped only when cmux confirms every terminal ended, so running a
    failed or interrupted stop again finishes it. Anything cmux cannot settle
    — it did not answer, the terminals could not be read, or one did not end —
    is :class:`RefusedCmuxUnsettled`, never read as "not running" or
    "stopped".

    The caller is inside when either signal says so: *caller_terminal*, the
    terminal id in camp's environment, is one of the terminals, or the process
    cmux started in one of them is in *caller_lineage()*, the pids camp
    descends from. The environment alone never says the caller is outside,
    since it may be missing or name a terminal in another row. Inside is
    :class:`RefusedInsideSession`; a lineage that cannot be read (it raises
    ``ProcessTableUnreadable`` or ``CallerPlaceUnknown``) is unsettled. Both
    are decided before anything is closed.

    No preview is built and the workspace's window record is not touched:
    the record describes tmux windows, and a cmux session is not rebuilt
    from it. The outcome's preview is the unlisted one, so its JSON window
    fields are null rather than a count camp never took.
    """
    unlisted = StopPreview(listed=False)

    def unsettled(why: str | None, **more: Any) -> RefusedCmuxUnsettled:
        return RefusedCmuxUnsettled(
            slug=slug, group=group, tmux_session=row, preview=unlisted, reason=why or "cmux did not answer", **more
        )

    def inside(own: Sequence[str]) -> RefusedInsideSession:
        return RefusedInsideSession(
            slug=slug, group=group, tmux_session=row, preview=unlisted,
            terminals=tuple(terminals), own_terminals=tuple(own),
        )

    leftovers, why = read_leftovers(workspace_dir)
    if leftovers is None:
        return unsettled(why)
    rows, why = cmux.find(row)
    if rows is None:
        return unsettled(why)
    if not rows and not leftovers:
        return NotRunning(slug=slug, group=group, tmux_session=row, preview=unlisted)
    if len(rows) > 1:
        return unsettled(f"{len(rows)} cmux rows are named {row}")
    terminals: list[str] | None = []
    if rows:
        terminals, why = cmux.row_terminals(rows[0].id)
        if terminals is None:
            return unsettled(why)
    terminals = list(dict.fromkeys([*terminals, *leftovers]))

    own, why = _own_terminals(cmux, terminals, caller_terminal, caller_lineage)
    if own is None:
        return unsettled(
            f"camp cannot tell whether it runs inside one of its terminals — {why}", maybe_inside=inside(terminals)
        )
    if own:
        return inside(own)

    why = write_leftovers(workspace_dir, terminals)
    if why is None and rows:
        # A terminal opened since the row was read is neither recorded nor
        # known not to be the caller's.
        now, why = cmux.row_terminals(rows[0].id)
        if now is not None and not set(now) <= set(terminals):
            return unsettled(
                "a terminal was opened in the row during the stop, so nothing was closed", next_step="run it again"
            )
    if why is None and rows:
        why = cmux.close_row(rows[0].id)
    if why is not None:
        return unsettled(why)
    left = cmux.end_terminals(
        terminals, poll_timeout=poll_timeout, poll_interval=poll_interval, sleep=sleep, monotonic=monotonic
    )
    # Not being able to shorten the record is harmless: a terminal that has
    # ended is found ended by the next stop.
    write_leftovers(workspace_dir, list(left))
    if left:
        return unsettled(
            f"{'the row closed but its ' if rows else ''}terminals {', '.join(left)} did not end "
            f"({_reasons(left)})",
            next_step=(
                "running this again tries them again; to keep one running instead, "
                f"delete {leftovers_path(workspace_dir)}"
            ),
        )

    result = poll_for_absence(
        cmux,
        row,
        sleep=sleep,
        monotonic=monotonic,
        poll_timeout=poll_timeout,
        poll_interval=poll_interval,
    )
    if result is None:
        return unsettled(None)
    if result:
        return Stopped(slug=slug, group=group, tmux_session=row, preview=unlisted)
    return StillPresent(slug=slug, group=group, tmux_session=row, preview=unlisted, backend="cmux")


def _reasons(left: Mapping[str, str]) -> str:
    return "; ".join(dict.fromkeys(left.values()))


def _own_terminals(
    cmux: Any,
    terminals: list[str],
    caller_terminal: str | None,
    caller_lineage: Callable[[], Collection[int]],
) -> tuple[tuple[str, ...] | None, str | None]:
    """Those of *terminals* the caller runs in, or ``(None, why)`` when camp
    cannot tell. The environment naming one settles that the caller is inside
    even when its lineage cannot be read, but not where: any of them may then
    be the caller's."""
    named = [t for t in terminals if t == caller_terminal]
    found: list[str] | None = []
    why = None
    if terminals:
        try:
            found, why = cmux.terminals_running(terminals, caller_lineage())
        except (ProcessTableUnreadable, CallerPlaceUnknown) as exc:
            found, why = None, str(exc)
    if found is None and not named:
        return None, why
    if found is None:
        return tuple(terminals), None
    return tuple(dict.fromkeys([*named, *found])), None


def close_own_cmux_session(
    inside: RefusedInsideSession,
    *,
    cmux: Any,
    poll_timeout: float = POLL_TIMEOUT_SECONDS,
    poll_interval: float = POLL_INTERVAL_SECONDS,
) -> str | None:
    """Close the cmux session the caller itself runs in, which
    :func:`stop_cmux_session` refused as *inside*: for `camp remove`, once
    everything else it had to do is done.

    The other terminals go first, each taken out of the row and ended, while
    the row still shows the caller's own: when one does not end, the row and
    the caller's terminals are left, so camp lives to report it where the
    operator can read it. Then the row is closed and the caller's terminals
    are ended, which normally ends camp. Returns ``None`` when the session is
    gone, else why not and what still runs. A row the operator closed in the
    meantime only leaves its terminals to end.
    """
    row = inside.tmux_session
    terminals = inside.terminals

    def not_closed(why: str | None) -> str:
        names = f" with terminals {', '.join(terminals)}" if terminals else ""
        return f"{why or 'cmux did not answer'}; still running: cmux row {row}{names}"

    rows, why = cmux.find(row)
    if rows is None:
        return not_closed(why)
    if len(rows) > 1:
        return not_closed(f"{len(rows)} cmux rows are named {row}")
    if rows:
        tabs, why = cmux.row_tabs(rows[0].id)
        if tabs is None:
            return not_closed(why)
        terminals = tuple(dict.fromkeys([*terminals, *(terminal for _tab, terminal in tabs)]))
        for tab, terminal in tabs:
            if terminal not in inside.own_terminals:
                why = cmux.close_tab(tab)
                if why is not None:
                    return not_closed(why)
    wait = {"poll_timeout": poll_timeout, "poll_interval": poll_interval}
    left = cmux.end_terminals([t for t in terminals if t not in inside.own_terminals], **wait)
    if left:
        terminals = (*left, *inside.own_terminals)
        return not_closed(_reasons(left))
    terminals = inside.own_terminals
    if rows:
        now, why = cmux.row_terminals(rows[0].id)
        if now is None:
            return not_closed(why)
        opened = [t for t in now if t not in terminals]
        if opened:
            terminals = (*opened, *terminals)
            return not_closed("a terminal was opened in the row during the removal")
        why = cmux.close_row(rows[0].id)
        if why is not None:
            return not_closed(why)
    left = cmux.end_terminals(terminals, **wait)
    if left:
        return f"its row closed but {_reasons(left)}; still running: terminals {', '.join(left)}"
    return None
