"""Harness-installer interface for trailhead.

A *harness* is an AI code harness that trailhead can install agent-plugins into
(Claude Code today; Codex, OpenCode, Copilot, … in the future).  Each harness is
a "trailhead-plugin" — a concrete implementation of this interface.  ``install``
and ``uninstall`` are harness-agnostic; they compose the generic plugin trees
(:mod:`trailhead.compose` / :mod:`trailhead.wire`) and delegate the
harness-specific registration tail to a :class:`Harness`.

Authoring a new harness
-----------------------
Subclass :class:`Harness`, set the class attribute ``name`` to the canonical
harness key (snake_case, e.g. ``"codex"``), implement ``detect`` (does this
harness's config exist on the machine?) and the install/registration methods,
then register the class in :mod:`trailhead.harness` (the factory).  The
composed plugin trees are written for you by ``wire`` into
``composed_root = self.composed_root(state_dir)`` — your methods only have to
make that tree live in the harness and record what is installed.

Per-harness isolation
---------------------
Each harness composes into its OWN root (``state_dir/composed/<name>/``) with its
own registration markers, so multiple harnesses never collide.

Design axioms
-------------
This interface is the seam that makes trailhead harness-agnostic (Axiom 1) while
still taking full advantage of each harness (Axiom 2): harness-specific behavior
lives behind this class, never in the shared install/compose/wire path. To use a
harness capability the interface doesn't yet express, widen this seam (add a
method with a safe default) rather than branching on a harness name in the core.
See ``docs/vision.md``.
"""

from __future__ import annotations

import enum
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from trailhead.launch_profile import BrokerLaunch, ResolvedProfile


class HarnessError(Exception):
    """Raised for unknown / unsupported harness names."""


#: Emitted by the base-class ``install_user_ruleset`` default when a harness has
#: no user-ruleset support.  Degrade VISIBLY: a no-op install must never leave a
#: user believing the ruleset was written (Axiom 2 — widen the seam with a safe,
#: honest default).  Pinned by ``test_harness.py``.
UNSUPPORTED_RULESET_NOTICE = (
    "trailhead: this harness has no user-level ruleset support; nothing was installed."
)


@dataclass(frozen=True)
class SessionRecord:
    """One session as enumerated by a harness.

    ``session_id`` is the record's identity — callers diff snapshots on
    ``session_id``, never on whole-record equality. ``started_at`` is always
    timezone-aware UTC, never naive. Harness-native fields beyond this set are
    dropped, never passed through. ``cwd`` is the session's LAUNCH root — the
    directory it was started under — never its current working directory,
    which may have since changed.
    """

    session_id: str
    cwd: Path
    kind: str
    #: this session is of a class the harness can remote-address — NOT a
    #: liveness flag (every enumerated record is live) and conveys NO attach
    #: capability or authorization (no attach-authz model exists; a consumer
    #: building attach must define one first). Not a connection probe.
    controllable: bool
    name: str | None
    pid: int | None
    started_at: datetime | None


#: Characters an :class:`AccountIdentity` label may never carry — the C0
#: controls (NUL among them), DEL, and the C1 controls. A label is printed
#: verbatim to a terminal by a caller of this seam, so this is enforced at
#: CONSTRUCTION, here in the base class, rather than trusted to whichever
#: harness implementation happens to produce clean values today — the seam
#: is harness-agnostic by design, and every future harness inherits the same
#: guarantee without having to reimplement it.
_IDENTITY_FORBIDDEN_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


@dataclass(frozen=True)
class AccountIdentity:
    """The operator-facing identity of an account a launch will land on, plus
    whether that account has configuration behind it.

    Both fields come from the SAME resolution a harness uses to produce the
    launch binding (:meth:`Harness.session_launch_env_set`), so the identity,
    the existence check, and the binding cannot disagree — there is no second,
    independent reader of "does this account have configuration" answering a
    question the binding resolution already settled.

    ``label`` is the account's human-readable identity — never validated for
    anything beyond the control-character guard below; a harness decides what
    a label looks like. ``has_config`` is whether that account has
    configuration on disk, independent of whether the account was declared or
    defaulted.
    """

    label: str
    has_config: bool

    def __post_init__(self) -> None:
        found = _IDENTITY_FORBIDDEN_CHARS.search(self.label)
        if found:
            raise HarnessError(
                f"AccountIdentity: label {self.label!r} contains the control "
                f"character {found.group()!r}. An identity is printed verbatim "
                "to a terminal and may never carry a control or escape sequence."
            )


class AccountAuthentication(enum.Enum):
    """Whether an account can authenticate — three-valued by construction.

    A plain ``bool`` (or ``Optional[bool]``) makes "cannot tell" representable
    only as ``None``/``False`` under a truthiness test, so a caller who forgets
    to special-case it silently reads "cannot tell" as "not authenticated" —
    exactly the confident wrong answer this seam exists to remove. An enum
    member has no truthiness a caller can fall back on by accident: every
    caller must name the member it means.
    """

    AUTHENTICATED = "authenticated"
    NOT_AUTHENTICATED = "not-authenticated"
    CANNOT_TELL = "cannot-tell"


@dataclass(frozen=True)
class SessionTranscript:
    """One on-disk session transcript, as enumerated from a harness's own store.

    This is a TRANSCRIPT, not a "resumable session" — the raw pool a harness
    reports here includes sessions that are still live and therefore not
    actually recoverable. Subtracting the live set to produce an
    operator-facing "what can I resume" listing is the CALLER's job; this
    seam makes no liveness judgment and its noun stays honest about that.

    ``session_id`` is the transcript's filename stem, already checked against
    the same validity guard :meth:`Harness.session_resume` applies to its own
    argument — every id this method yields is therefore already safe to pass
    straight into ``session_resume`` without a caller re-validating it.

    ``cwd`` is the session's START-of-session working directory, read from
    INSIDE the transcript — never inferred from where the transcript file
    happens to live on disk (a harness's on-disk layout for its store is that
    harness's own knowledge, and any munging it does to build a directory name
    is typically lossy and not safely reversible). ``None`` means the harness
    could not extract a cwd — an unreadable, undecodable, or cwd-less
    transcript — and a caller must report that as "unreadable", never guess a
    location for it.

    ``modified_at`` is always timezone-aware UTC, taken from the transcript
    file's own mtime — never naive, and never a timestamp parsed out of the
    transcript's own content (which this seam does not read for that
    purpose).

    ``resumable`` is whether the harness's own resume offering would list this
    transcript — a harness-neutral answer, not a liveness one. It is ``False``
    for a transcript the harness itself would not offer back (for example one
    belonging to a member of a multi-agent team, which cannot be meaningfully
    resumed on its own), and ``True`` otherwise. The row is still yielded either
    way: a caller that must find every file the harness wrote (to move or delete
    it) walks these rows, so a non-resumable row is flagged, never dropped. A
    caller deciding what an operator could recover reads this; whether the
    session is still running remains the caller's own judgment.
    """

    session_id: str
    cwd: Path | None
    modified_at: datetime
    resumable: bool = True


@dataclass(frozen=True)
class EvalRunner:
    """How to run one prose-eval case: the argv to exec and the COMPLETE environment.

    ``env`` is the whole child environment, built from an allowlist — the caller
    execs with exactly this mapping and never merges its own environment in.
    """

    argv: list[str]
    env: dict[str, str]


@dataclass(frozen=True)
class SessionFile:
    """A file the launcher must write before it execs the session's argv.

    ``mode`` is the octal permission string (``"0600"``). The content holds no secret.
    The path lies where the session can neither read nor write, so the session cannot
    change what a program the harness runs outside the session's confinement will read.
    """

    path: str
    content: str
    mode: str


@dataclass(frozen=True)
class SessionStart:
    """How to start one confined session: the argv to exec and the env edits to apply.

    ``env_unset`` names variables the exec-owning caller removes from the child's
    environment first; ``env_set`` is then assigned on top — the same order
    :meth:`Harness.session_launch_env_unset` / :meth:`Harness.session_launch_env_set`
    document. The seam never execs.
    """

    argv: list[str]
    env_set: dict[str, str]
    env_unset: list[str]
    files: tuple[SessionFile, ...] = ()
    setup_sandbox: dict[str, list[str]] | None = None


@dataclass(frozen=True)
class WorkerDispatch:
    """How a session starts one worker, as data it follows; the seam never executes it.

    ``arguments`` is the harness's call minus the brief (the session adds its own prompt);
    ``worker_id_field`` names the field of the call's result that carries the worker's id, which the
    session passes to ``worker_usage``. ``model`` is None for a forked worker, which always runs on
    the operator's model. ``effort`` is the reasoning effort the call asks for, or None when it asks for
    none (the harness's own default applies).
    """

    kind: str
    role: str
    model: str | None
    tool: str
    arguments: dict[str, str]
    worker_id_field: str
    effort: str | None = None


@dataclass(frozen=True)
class UsageUnreadable:
    """A usage read that could not be answered: never zero, never an estimate. ``reason`` is a code."""

    reason: str


#: Token totals per model name: ``{model: {"input_tokens": n, "cache_creation_input_tokens": n,
#: "cache_read_input_tokens": n, "output_tokens": n}}``.
ModelTokens = dict[str, dict[str, int]]


class Harness(ABC):
    """Abstract installer for one AI code harness.

    Subclasses set the class attribute ``name`` (the canonical key) and implement
    the methods below.  All registration methods accept an injectable ``runner``
    (a ``callable(args: list[str], **kw)``) so tests never invoke a real CLI.
    """

    #: Canonical harness key, e.g. ``"claude_code"``.  Set on each subclass.
    name: str = ""

    def recognizes_process(self, comm: str, exe: str | None) -> bool:
        """Whether a running process, by command name *comm* and resolved executable
        path *exe* (``None`` when unreadable), is this harness itself.

        Recognition is from the process alone; the base default recognises nothing,
        so a harness that cannot be found by its process is simply never matched.
        """
        return False

    # -- detection ------------------------------------------------------------

    @classmethod
    @abstractmethod
    def detect(cls, env: dict[str, str]) -> bool:
        """Return True if this harness's configuration is present on the machine."""

    # -- CLI ------------------------------------------------------------------

    def cli_binary_name(self) -> str | None:
        """The name of this harness's command-line binary, or ``None`` when it has none.

        A supervised service resolves the binary's directory at enable time so a
        pane it starts can run it; a harness with no CLI to resolve keeps the
        default.
        """
        return None

    # -- layout ---------------------------------------------------------------

    def composed_root(self, state_dir: Path) -> Path:
        """Per-harness composed-tree root under ``state_dir``.

        Default: ``state_dir/composed/<name>``.  Plugin trees land at
        ``<composed_root>/plugins/<tool>/``.
        """
        return state_dir / "composed" / self.name

    # -- manifest -------------------------------------------------------------

    @abstractmethod
    def generate_manifest(self, tools: list[str], composed_root: Path) -> None:
        """Write whatever manifest the harness needs to discover the plugin trees."""

    # -- registration state (on-disk truth) -----------------------------------

    # ``env`` is how the caller names WHICH of a harness's configurations it
    # means. A composed tree is global — shared by every configuration of the
    # harness on the machine — but a harness may keep its install state per
    # configuration (Claude Code does: one state per config dir). A harness whose
    # state really is global simply ignores ``env``.

    @abstractmethod
    def is_registered(self, composed_root: Path, *, env: dict[str, str] | None = None) -> bool:
        """Return True if the marketplace/registry step has already run."""

    @abstractmethod
    def is_installed(
        self, tool: str, composed_root: Path, *, env: dict[str, str] | None = None
    ) -> bool:
        """Return True if ``tool`` is currently installed (per-tool marker present)."""

    @abstractmethod
    def installed_tools(
        self, composed_root: Path, *, env: dict[str, str] | None = None
    ) -> list[str]:
        """Return the sorted tool names currently installed for ``composed_root``.

        The enumeration counterpart to :meth:`is_installed`: ``doctor`` and
        ``uninstall`` discover which tools are installed through this method
        rather than re-deriving the harness's on-disk marker scheme themselves.
        """

    def composed_tree_in_use_elsewhere(
        self, composed_root: Path, *, env: dict[str, str] | None = None
    ) -> bool:
        """True if a configuration OTHER than the one ``env`` names still sources
        its plugins from ``composed_root``.

        ``uninstall`` consults this before deleting the composed tree: the tree is
        global, so tearing down one configuration must not pull the plugin source
        out from under another. The default is False — the right answer for a
        harness whose install state really is global, where the run tearing down
        is by definition the only consumer.
        """
        return False

    def manifest_name(self, composed_root: Path) -> str | None:
        """Display name of the harness manifest under ``composed_root``, or ``None``.

        Read-only report helper (used by ``doctor``).  The default has no named
        manifest; harnesses whose :meth:`generate_manifest` writes a named artifact
        override this.  Must never raise on a malformed/absent manifest.
        """
        return None

    def manifest_exists(self, composed_root: Path) -> bool:
        """Return True if a manifest file is present on disk, parseable or not.

        :meth:`manifest_name` returns ``None`` both when the manifest is absent AND
        when it exists but is malformed — a deliberate, already-tested collapse.
        This method exists so ``doctor`` can tell those two cases apart (existence
        only; it never parses). The default is False; harnesses whose
        :meth:`generate_manifest` writes a manifest file override this.
        """
        return False

    # -- install / uninstall --------------------------------------------------

    @abstractmethod
    def register(
        self, composed_root: Path, *, runner=None, env: dict[str, str] | None = None
    ) -> None:
        """Register the composed tree with the harness configuration ``env`` names."""

    @abstractmethod
    def install_tool(
        self, tool: str, composed_root: Path, *, runner=None, env: dict[str, str] | None = None
    ) -> None:
        """Install ``tool`` into the harness from the composed tree."""

    @abstractmethod
    def rewire_tool(
        self, tool: str, composed_root: Path, *, runner=None, env: dict[str, str] | None = None
    ) -> None:
        """Refresh an already-installed ``tool`` after recomposition."""

    @abstractmethod
    def unregister_tool(
        self, tool: str, composed_root: Path, *, runner=None, env: dict[str, str] | None = None
    ) -> None:
        """Uninstall one ``tool`` from the harness (keeping the user's data)."""

    @abstractmethod
    def unregister_marketplace(
        self, composed_root: Path, *, runner=None, env: dict[str, str] | None = None
    ) -> None:
        """Remove the harness registration for the composed tree (once, after all tools)."""

    # -- user-level rulesets --------------------------------------------------
    #
    # A *user-level ruleset* is harness-global agent guidance (e.g. lore's
    # write-prohibition rules) installed once per machine, NOT per project.  This
    # capability is deliberately CONCRETE with a safe default — unlike every
    # method above, it is NOT ``@abstractmethod``.  That asymmetry is the point:
    # a harness that can't express user rulesets shouldn't have to (Axiom 2 — to
    # use a capability the seam doesn't yet express, widen the seam with a safe
    # default rather than forcing every harness to implement it).
    #
    # The safe default DEGRADES VISIBLY: ``user_ruleset_path`` → ``None``,
    # ``user_ruleset_status`` → ``"unsupported"``, and ``install_user_ruleset``
    # writes nothing but emits ``UNSUPPORTED_RULESET_NOTICE`` so a user is never
    # left believing the ruleset installed.  Harnesses that DO support it (e.g.
    # Claude Code → ``~/.claude/rules/<name>.md``) override all three.
    #
    # All three accept an injectable ``env`` so a caller can redirect the harness
    # config dir; the defaults ignore it (there is nothing to resolve), but every
    # caller may pass it uniformly without knowing which harness it holds.
    #
    # ``name`` CONTRACT: a ruleset name is an opaque identifier, not a path — it
    # may never contain a path separator, ``..``, or a leading dot.  An
    # implementation that turns the name into a filesystem path writes OUTSIDE
    # any trailhead-owned tree (into the user's harness config dir), so it MUST
    # reject a name violating this before creating a directory or writing a byte,
    # raising ``HarnessError`` — which the CLI renders as a clean
    # ``trailhead: <message>``.  Callers must not rely on their own name-building
    # being the only guard.

    def install_user_ruleset(
        self, name: str, content: str, *, env: dict[str, str] | None = None
    ) -> None:
        """Install a user-level ruleset; default no-op that announces itself."""
        print(UNSUPPORTED_RULESET_NOTICE)

    def user_ruleset_path(self, name: str, *, env: dict[str, str] | None = None) -> Path | None:
        """Path to the installed ruleset, or ``None`` when unsupported."""
        return None

    def user_ruleset_status(
        self, name: str, content: str, *, env: dict[str, str] | None = None
    ) -> str:
        """One of ``current`` / ``stale`` / ``missing`` / ``unsupported``."""
        return "unsupported"

    # -- session transcripts --------------------------------------------------
    #
    # A *session transcript* is the harness's on-disk record of one agent
    # session.  Same asymmetry as the user-ruleset trio above: CONCRETE with a
    # safe default, so a harness with no transcript concept doesn't have to
    # implement it.  Everything about a harness's transcript LAYOUT (config dir,
    # directory munging, file extension) lives in that harness's module — the
    # core only ever receives a resolved path or ``None``.
    #
    # The default degrades to ``None`` — "this harness cannot tell you where the
    # transcript is".  Callers must treat ``None`` as unresolvable and say so;
    # they must never synthesize a path of their own.

    def session_transcript_path(
        self, session_id: str, workspace: Path, *, env: dict[str, str] | None = None
    ) -> Path | None:
        """Resolve the on-disk transcript for ``session_id``, or ``None``.

        ``workspace`` is the session's START-OF-SESSION working directory (for
        camp, the workspace root) — harnesses that key their transcript layout on
        the launch cwd need it, and it must never be inferred from the CALLER's
        cwd, which has usually moved by capture time.

        Returns ``None`` when the harness has no transcript concept, when the
        transcript does not exist, or when ``session_id`` is not a usable path
        component.  Never raises for an absent transcript.

        ``env`` overrides the process environment (hermetic tests, and callers
        that already carry an injected env); ``None`` means ``os.environ``.
        """
        return None

    # -- workers ----------------------------------------------------------------
    #
    # Defaults degrade to ``None`` ("this harness cannot tell you / cannot do that"); a caller
    # treats None as unavailable or unknown and never fills it in itself.

    def worker_dispatch(
        self, role: str, kind: str, model: str | None, effort: str | None = None
    ) -> WorkerDispatch | None:
        """How to start a worker of ``kind`` ("ordinary" or "forked") in ``role``, or None.

        None when this harness cannot start that kind; it never substitutes the other kind.
        ``model`` is a tier alias for an ordinary worker and None for a forked one. ``effort`` is a
        reasoning-effort level (low, medium, high) for an ordinary worker, or None; a harness whose call
        cannot carry an effort ignores it.
        """
        return None

    def worker_role(self, payload: object) -> str | None:
        """The craft worker role that made the tool call a hook payload describes, or None.

        None when this harness cannot tell, the call is the operator's own, another plugin's agent
        made it, or the payload is unreadable. Never raises.
        """
        return None

    def worker_usage(
        self, session_id: str, worker_id: str, *, env: dict[str, str] | None = None
    ) -> ModelTokens | UsageUnreadable | None:
        """One worker's tokens per model over its whole transcript.

        None means this harness cannot say; a ``UsageUnreadable`` means it can but the transcript is
        missing, cut off or refused. Never an estimate.
        """
        return None

    def worker_running(self, session_id: str, worker_id: str, *, env: dict[str, str] | None = None) -> bool | None:
        """Whether the worker ``worker_id`` of session ``session_id`` is still running.

        True while it runs, False once it has ended (finished, or gone silent long enough that it cannot
        still be running), None when this harness cannot tell. A caller treats None as "assume it has
        ended" and never waits on it.
        """
        return None

    def session_usage(
        self, session_id: str, *, env: dict[str, str] | None = None
    ) -> ModelTokens | UsageUnreadable | None:
        """The operator session's running tokens per model, its own transcript only (never its workers').

        None means this harness cannot say. Never an estimate.
        """
        return None

    def current_session_id(self, env: dict[str, str]) -> str | None:
        """The id of the session ``env`` belongs to, or None when this harness does not name one."""
        return None

    def session_transcript_stored_under(
        self, session_id: str, root: Path, *, env: dict[str, str] | None = None
    ) -> bool | None:
        """Whether ``session_id``'s stored transcript belongs to ``root`` or a
        directory beneath it, or ``None`` when this harness cannot say.

        Unlike :meth:`session_transcript_path`, which probes one exact start
        directory, this answers for ANY start directory at or below ``root`` — a
        session started deep inside a workspace is still that workspace's.

        ``None`` means the harness has no such concept, and is constant per
        harness.  ``False`` means it does and the session is not stored under
        ``root`` — including an unusable ``session_id`` or no stored transcript.

        ``env`` overrides the process environment; ``None`` means ``os.environ``.
        """
        return None

    # -- session resume -------------------------------------------------------
    #
    # Resuming a session means re-entering it as a fresh foreground process.  The
    # seam owns the ARGV — the exact binary, flag spelling, and argument order are
    # harness-specific knowledge and live in that harness's module only (Axiom 1).
    # A caller receives an already-safe token list and passes it through
    # untouched; it must never assemble, edit, or re-quote one of its own.
    #
    # Same degrading default as the transcript seam: ``None`` means "this harness
    # cannot be resumed", which a caller must report rather than paper over.
    #
    # The seam does NOT exec.  Deciding where and how to run the argv (in-process,
    # via a shell wrapper, not at all) belongs to the caller; splitting it this way
    # is what lets a core that must never exec still offer resume.

    def session_resume(self, session_id: str) -> list[str] | None:
        """Return the argv that re-enters ``session_id``, or ``None``.

        The argv is a list of individually-quoted-free tokens suitable for a
        direct ``exec``: no shell is implied and no element needs further
        escaping.

        Returns ``None`` when the harness has no resume concept, or when
        ``session_id`` is not a shape the harness accepts — a malformed id must
        never be smuggled into an argv a caller will run.
        """
        return None

    def session_start_hook_session_id(self, payload: str) -> str | None:
        """The id of the session a session-start hook fired for, read from the
        *payload* the harness handed that hook, or ``None``.

        A harness that runs a hook when a session starts tells the hook which
        session it is; only the harness knows the payload's shape, so a caller
        hands the raw payload over and never parses it itself. The answer is
        the same id :meth:`session_resume` re-enters, so a caller can record it
        at start and resume it later.

        Returns ``None`` when the harness has no session-start hook, when the
        payload names no session, or when the id it names is not a shape
        :meth:`session_resume` would accept — an id a caller records is one it
        will later hand to an argv.
        """
        return None

    # -- session transcript destination ---------------------------------------
    #
    # A transcript DESTINATION is where an arriving conversation's transcript
    # must be WRITTEN on this machine, computed for a target directory whether
    # or not any transcript is there yet — the write-side sibling of
    # ``session_transcript_path`` above, which only ever resolves a file already
    # on disk. Same asymmetry as the two seams above it: CONCRETE with a safe
    # default, so a harness with no transcript concept doesn't have to implement
    # composition either. Everything about how a destination is derived (the
    # projects-directory layout, the munging rule) is that harness's own
    # knowledge and stays in its module.
    #
    # The default degrades to ``None`` — "this harness cannot tell you where an
    # arriving transcript belongs". Callers must treat ``None`` as an
    # unresolvable hard refusal and must never synthesize a destination path of
    # their own; a harness that DOES implement this may also raise
    # ``HarnessError`` for a refusal a caller cannot safely treat as "just
    # unresolvable" (for example, a computed destination that collides with
    # another workspace's existing transcript) — a caller must treat that raise
    # the same way it treats ``None``: a hard stop, never a path of its own.

    def session_transcript_destination(
        self, session_id: str, workspace: Path, *, env: dict[str, str] | None = None
    ) -> Path | None:
        """Compose the path an arriving transcript for ``session_id`` MUST occupy
        under ``workspace``, or ``None``.

        ``workspace`` is the TARGET machine's directory the session will run
        under — the same start-of-session meaning ``session_transcript_path``
        gives it, never inferred from the caller's own cwd.

        Returns ``None`` when the harness has no transcript-destination concept,
        when ``session_id`` is not a usable path component, or when
        ``workspace`` is not an absolute path (never resolved against this
        process's own cwd — a relative workspace names nothing safe to write
        into).

        ``env`` overrides the process environment, exactly as in
        :meth:`session_transcript_path`.
        """
        return None

    # -- transcript workspace rewrite ------------------------------------------
    #
    # A transcript's recorded root travels with it verbatim when a conversation
    # crosses hosts — left alone, an arrived transcript would point at the
    # SENDING host's directory forever. This harness's own transcript discovery
    # (``session_transcripts`` above) does not need the correction: it discovers
    # a conversation by its projects-key directory alone and treats the live
    # invocation directory as ground truth, announcing a correction when the
    # stored value differs. Camp DOES need it: its resume recovers the launch
    # root from the transcript's recorded root and refuses when that path does
    # not exist, and its workspace-scoped listing filters on the recorded root
    # being relative to the workspace. Un-rewritten, an arrived conversation
    # would neither be listed nor resumable on the receiving host.
    #
    # A pure, streaming, per-file transform: given a transcript and an old/new
    # root, it rewrites the recorded root and nothing else, one line at a time,
    # so a transcript hundreds of megabytes wide is never held in memory whole.
    # Only the field(s) a harness structurally records a root in are touched —
    # a field that only ever carries a root as free-form prose (a user-message
    # body, say) is deliberately left alone: rewriting free text would corrupt
    # the record rather than relocate it.
    #
    # Same degrading default as the seams above: ``False`` means "this harness
    # has no transcript-rewrite concept", so ``destination`` is left untouched.
    # A harness that DOES implement this may raise ``HarnessError`` to refuse
    # the WHOLE transcript outright — a recorded root that is not under
    # ``old_root`` at all, which this seam must never pass through unrewritten.
    # A caller must treat that raise as a hard, fail-closed stop: nothing is
    # written to ``destination``.

    def rewrite_transcript_workspace(
        self,
        source: Path,
        destination: Path,
        old_root: Path,
        new_root: Path,
        *,
        keep_foreign_roots: bool = False,
    ) -> bool:
        """Rewrite ``source``'s recorded root from ``old_root`` to ``new_root``,
        streaming the result into ``destination``.

        Every field this harness structurally records a root in is rewritten
        from ``old_root`` to ``new_root``; every other field is byte-identical
        to the input. ``destination``'s parent directory must already exist —
        creating it is the caller's responsibility, not this method's.

        Returns ``False`` when this harness has no transcript-rewrite concept —
        ``destination`` is left untouched. Returns ``True`` on a completed
        rewrite.

        Raises ``HarnessError`` to refuse the whole transcript when a line
        records a root that is not under ``old_root`` — passing such a line
        through unrewritten would leave a foreign, sending-host path inside a
        relocated file. Nothing is written to ``destination`` on a refusal.

        ``keep_foreign_roots`` copies such a line through verbatim instead of
        refusing — for a transcript whose recorded root never decides where
        it is placed, such as a subagent's that ran in its own isolated
        worktree.
        """
        return False

    # -- session retention setting -----------------------------------------
    #
    # Harnesses delete their own session transcripts on a schedule, on a
    # setting whose spelling is harness knowledge and stays in the harness
    # module.

    def session_retention_setting(self) -> str | None:
        """Name of the setting controlling the retention window, or ``None``.

        A warning that a transcript is about to be deleted is only actionable if
        it says what to change — but the SPELLING of that setting is
        harness-specific knowledge, so a core caller asks for it here rather than
        naming any harness's key itself.  ``None`` means "not reportable", and a
        caller must then omit the remedy rather than invent one.
        """
        return None

    # -- session launch environment & enumeration -------------------------
    #
    # A caller that composes a brand-new session (the workspace's new-window
    # key, provisioning's trust seed) asks ``session_launch_env_unset`` for
    # what to scrub and ``session_launch_env_set`` for what to assign, then
    # applies them itself at spawn time, in that ORDER — scrub, then assign —
    # so a harness can express a default as a name's absence and a declared
    # value as an assignment of the same name. Neither composes or execs
    # anything; the seam never sets a child's cwd either. Enumeration lists
    # sessions already running.
    #
    # Both are CONCRETE with degrading defaults, following the same
    # convention as ``session_resume`` above: ``None`` means "this harness
    # has no such concept".
    #
    # Both-or-neither invariants (enforced by ``test_harness.py``, not by
    # this class): ``session_launch_env_unset`` and ``session_launch_env_set``
    # must be overridden together or not at all. Likewise, ``session_enumerate``
    # and ``parse_session_list`` must be overridden together or not at all. A
    # half-implemented harness is worse than an unimplemented one: it
    # advertises a capability it cannot actually honor.

    def eval_runner(
        self,
        *,
        plugin_dir: Path,
        case: str,
        runs: int,
        model: str,
        allow_tools: list[str],
        max_cost_usd: float,
        json_path: Path,
        output_dir: Path,
        env: dict[str, str],
        eval_dir: str | None = None,
        tmpdir: Path | None = None,
    ) -> EvalRunner | None:
        """The argv and allowlist environment that run one eval case, or ``None``.

        ``None`` means "this harness has no prose-eval runner". ``env`` is the
        caller's environment, which the harness filters down to what its runner
        needs; nothing outside that allowlist may reach the child. ``eval_dir``
        names the directory below the plugin that holds the cases, when it is
        not the runner's default. ``tmpdir`` is a private directory the caller
        created and will remove; a runner that needs its temp directory placed
        puts it in the child environment.
        """
        return None

    def session_launch_env_unset(self) -> list[str] | None:
        """Env var names a launching caller must scrub before spawning, or ``None``.

        Launching a new session from inside an existing harness session
        leaks parent markers and credentials to the child. With Claude Code
        specifically, an unscrubbed child becomes invisible to enumeration
        and inherits the parent's session access token.

        The tmux case: a tmux server started by an agent propagates its
        launch-time environment to every pane subsequently opened in that
        server, so the scrub must happen at spawn — via ``env -u`` on the
        launch command or ``tmux set-environment -u`` on the target
        variables — not after the fact. A pre-existing, user-started tmux
        server is typically already clean, but the scrub is mandatory
        regardless of that; a caller must not skip it based on a guess about
        the server's provenance.

        The returned list is a FLOOR, not an exhaustive guarantee: a harness
        CLI may add new leaking variables in a later version, so a caller
        must not treat this list as proof of complete coverage.

        Returns ``None`` only when launch itself is unsupported. A
        launch-capable harness with nothing to scrub returns ``[]``, per the
        both-or-neither invariant above — ``None`` here means "launch
        unsupported", never "nothing to scrub".
        """
        return None

    def session_launch_env_set(
        self, account: str | None, *, env: dict[str, str] | None = None
    ) -> dict[str, str] | None:
        """Env assignments binding a launched session to *account*, or ``None``.

        The companion to :meth:`session_launch_env_unset`: that one names what a
        caller must REMOVE from the child's environment, this one names what it
        must ADD. Both are applied by the exec-owning caller at spawn time; the
        seam itself never mutates an environment.

        ``account`` is an OPAQUE, harness-neutral string — whatever a caller's
        own configuration declares. Only the harness knows what an account is
        named on disk and which variable expresses it, so the variable NAME
        never appears in core; a caller merges the returned mapping and reads
        none of its keys.

        ``None`` for ``account`` means "the caller declared nothing", NOT
        "inherit". The child must never be left on whichever account its ambient
        environment happened to carry — a long-lived process supervisor
        propagates its own launch-time environment to every child it starts, so
        "inherit" does not mean "inherit from the caller".

        How a harness STATES its own default is its own business, and it is
        legitimately an empty mapping: some defaults have no value that
        reproduces them, and are expressed instead as the variable's ABSENCE, by
        naming it in :meth:`session_launch_env_unset`. That is why the two
        methods are one contract — the caller applies the scrub first and the
        assignments second, so a default stated as absence and a declared account
        stated as a value both survive an ambient value naming something else.
        An empty mapping is therefore never "nothing to say"; it says the scrub
        already carries the whole answer.

        ``env`` is the environment the resolution reads — the same injection
        point every other env-reading method here takes — defaulting to the
        process environment when ``None``. It is READ, never written.

        Implementations RAISE :class:`HarnessError` — they do not return
        ``None`` — for an ``account`` they cannot honor, naming the offending
        value, and for an ``account`` that contradicts another statement of
        intent already present in ``env``. ``None`` from a concrete override is
        forbidden for the same reason it is on
        :meth:`session_launch_env_unset`: it means "launch unsupported", and a
        caller reading it as "nothing to set" reinstates the inheritance this
        method exists to remove. A launch-capable harness answers a concrete
        mapping, empty or not.

        Returns ``None`` only from this base default — the harness cannot launch
        sessions at all.
        """
        return None

    def session_start(
        self,
        profile: ResolvedProfile,
        directory: Path,
        prompt: str | None,
        *,
        interactive: bool,
        account: str | None,
        env: dict[str, str] | None = None,
        broker: BrokerLaunch | None = None,
        session_dir: Path | None = None,
        forge_config_dir: Path | None = None,
    ) -> SessionStart | None:
        """How to start a session confined to *profile* in *directory*, or ``None``.

        ``profile`` is a resolved :class:`~trailhead.launch_profile.ResolvedProfile`:
        what the session may write, read, reach and use. ``directory`` is where it
        starts. ``prompt`` is its first instruction, or ``None``. ``interactive``
        selects between a session a person attaches to and a headless one; either
        way the session NEVER prompts for a permission — an action outside what the
        profile allows is refused and the session carries on. ``account`` and ``env``
        carry the same meaning as on :meth:`session_launch_env_set`; the returned
        ``env_set`` / ``env_unset`` are that seam's answers for ``account``.

        A profile may only NARROW what the account's own user-level configuration
        already permits. An implementation RAISES :class:`HarnessError`, naming the
        offending entry, when the profile would widen it, and when it cannot
        establish what the user-level configuration permits or that the confinement
        will be enforced. A refusal is never expressed by returning ``None``.

        When the profile names the Outpost broker server, ``broker`` says how to reach it;
        an implementation raises :class:`HarnessError` rather than render a session
        without the server. Any config the rendering needs a file for comes back in
        ``SessionStart.files`` for the caller to write; the argv names those paths.
        A profile naming no MCP servers has an empty MCP config written to ``session_dir``,
        the directory Outpost accepts that session's files in; an implementation raises
        :class:`HarnessError` when it is not given one.

        A launch given ``forge_config_dir`` may read that one directory, which holds the forge CLI's
        config the caller places for the session; the rest of the state the profile denies stays denied.

        The seam never execs: the caller owns the spawn. An implementation's one
        permitted side effect is the per-directory trust record a harness needs so
        its own first-run trust prompt does not stop a never-prompt session; it is
        written only after every refusal check has passed.

        Returns ``None`` only from this base default — the harness cannot start
        confined sessions, and a caller must treat that as a refusal, never as
        "start it unconfined".
        """
        return None

    def setup_sandbox(
        self,
        profile: ResolvedProfile,
        *,
        account: str | None,
        env: dict[str, str] | None = None,
        platform: str | None = None,
    ) -> dict[str, list[str]] | None:
        """The ``setup_sandbox`` section a session of *profile* would carry, needing no directory.

        The same three keys :attr:`SessionStart.setup_sandbox` carries, for a caller that
        needs the rules before the session's directory exists. Raises
        :class:`HarnessError` like :meth:`session_start` for settings it cannot read or
        confine. Returns ``None`` only from this base default — the harness cannot
        derive one, and a caller must treat that as a refusal.
        """
        return None

    def session_launch_account_identity(
        self, account: str | None, *, env: dict[str, str] | None = None
    ) -> AccountIdentity | None:
        """The identity of the account a launch with *account* lands on, and
        whether that account has configuration behind it — answered from the
        SAME resolution :meth:`session_launch_env_set` uses to produce the
        binding, so a caller never has to read a second, harness-specific
        resolver to learn whether the account it is about to bind to exists.

        ``account`` carries the same meaning as on
        :meth:`session_launch_env_set`: an opaque, harness-neutral string the
        caller declared, or ``None`` for "nothing declared — resolve the
        harness's own default".

        ``None`` for the RETURN means this harness offers no account-identity
        knowledge at all — the base-class default, and the answer for every
        harness but the one that overrides it. A harness offering identity for
        a declared account must offer it for the default too (a concrete
        override must answer for both ``account=None`` and a declared
        ``account``, or for neither): a report whose richness flips as a
        group's declaration changes, for no reason the operator can see, is
        worse than a uniformly plain one.

        Implementations RAISE :class:`HarnessError` — the same posture as
        :meth:`session_launch_env_set` — for an ``account`` they refuse
        outright, naming the offending value. A refusal is never expressed by
        returning ``None``: that stays reserved for "this harness has no
        identity concept", so a refusal is always distinguishable from a
        clean "no configuration behind this account" answer.

        Returns ``None`` only from this base default.
        """
        return None

    def session_launch_account_authentication(
        self, account: str | None, *, env: dict[str, str] | None = None
    ) -> AccountAuthentication:
        """Whether the account a launch with *account* lands on is authenticated.

        ``account`` carries the same meaning as on
        :meth:`session_launch_env_set`: an opaque, harness-neutral string the
        caller declared, or ``None`` for "nothing declared — resolve the
        harness's own default". ``None`` resolves to the harness's own
        default rather than inheriting whatever the ambient environment
        happens to carry — the same posture :meth:`session_launch_env_set`
        takes on the same input.

        Every other seam on this class answers ``None`` for "this harness has
        no such concept" — but ``None`` is exactly the collapse
        :class:`AccountAuthentication` exists to make impossible to write by
        accident, so this method departs from that convention deliberately:
        the base default is :attr:`AccountAuthentication.CANNOT_TELL`, not
        ``None``. Here, "no such concept" and "cannot tell" are the same
        honest answer — a harness with nothing to say about authentication
        genuinely cannot tell whether an account is authenticated — so a
        caller renders them identically rather than having to treat a missing
        capability as a separate case from an unreadable signal.

        Never prompts, never blocks on a network call, and never spawns an
        interactive process: a concrete override answers from a signal already
        at rest, not one it goes and fetches.

        Returns :attr:`AccountAuthentication.CANNOT_TELL` only from this base
        default.
        """
        return AccountAuthentication.CANNOT_TELL

    def session_enumerate(self, workspace: Path | None = None) -> list[str] | None:
        """Return the argv that lists this harness's live sessions, or ``None``.

        Like ``session_resume``, the seam owns the
        ARGV — this method never execs; a caller runs it and hands the
        output to :meth:`parse_session_list`.

        ``workspace``, when given, scopes the listing with PREFIX semantics
        — "rooted under" — so a session launched in a member worktree
        beneath ``workspace`` is in scope, not just a session launched
        exactly at ``workspace`` itself.

        An implementation MAY raise :class:`HarnessError` on a ``workspace``
        that is unsafe to place in its argv — one whose string form begins
        with ``-`` reads as a flag in the value slot of whatever option
        carries it. That is argv safety, not filesystem validation: this
        method never checks that ``workspace`` exists. Note the asymmetry a
        caller must respect — ``session_id`` is
        guard-checked wherever it reaches an argv, so it is provably free of
        shell-active characters; ``workspace`` is not. The returned argv is
        safe to EXEC; it is not guaranteed safe to hand to a shell.

        Returns ``None`` when the harness has no enumeration concept.
        Parsing the returned output into :class:`SessionRecord` values is
        :meth:`parse_session_list`'s job, not this method's.
        """
        return None

    def parse_session_list(self, output: str) -> list[SessionRecord] | None:
        """Parse :meth:`session_enumerate`'s raw output into records.

        Failure semantics, binding on every implementation:

        - Returns ``None`` ONLY from this base default — "this harness has
          no enumeration/parse concept." A concrete override must never
          return ``None``.
        - Returns ``[]`` ONLY for a well-formed, empty listing.
        - RAISES :class:`HarnessError` on output that cannot be decoded —
          never silently drops it and never returns ``None`` for that case.
          Every raised error names the offending field (or the decode
          failure, which belongs to no single field) and carries a
          BOUNDED excerpt of the raw output — bounded across the whole
          payload, not per field, since a field such as ``cwd`` can carry a
          username-bearing path that must never spill unbounded into logs.
        - A record whose ``session_id``, ``cwd``, or ``kind`` is absent,
          null, or of the wrong type RAISES — those three are required, and
          neither a record's identity nor its location can be guessed. This
          is a positive rule, not merely the complement of the next one.
        - ``name``, ``pid``, and ``started_at`` map to ``None`` when absent,
          null, or of the wrong type — they are optional fields, and a
          malformed value degrades rather than raising. "Cannot be used"
          counts as malformed even when the type is right (an out-of-range
          ``started_at``, say): degrading costs one field, while raising
          would discard every well-formed record in the same payload.
        - An unrecognized ``kind`` is KEPT in the record, with
          ``controllable=False`` — a session of a kind this harness version
          doesn't yet classify is still a real, live session, not one to
          drop.

        Result order preserves the harness's own output order. Every parsed
        ``session_id`` satisfies the same validity guard that
        :meth:`session_resume` applies to its ``session_id`` argument.
        """
        return None

    # -- session transcript enumeration ----------------------------------------
    #
    # Enumerating a harness's session-transcript STORE is a different capability
    # from ``session_enumerate`` above: that method lists LIVE processes via the
    # harness's own CLI, so a session that has already exited is invisible to
    # it. This method instead reads the harness's on-disk transcript store
    # directly, so it can also see sessions that are no longer running. All
    # store-layout knowledge — where the store lives, how it is organized, what
    # counts as a "top-level" transcript versus a nested one, how a
    # start-of-session cwd is extracted from a transcript's contents — is
    # harness-specific and stays inside that harness's module (Axiom 1); the
    # core only ever receives resolved :class:`SessionTranscript` rows or
    # ``None``.
    #
    # Same degrading-default convention as every other seam in this module:
    # ``None`` means "this harness has no recovery concept at all," and a
    # caller must report that rather than assume an empty store. A concrete
    # override must NEVER raise for a missing or unreadable store: a store
    # that does not exist on disk yields ``[]``, and one individual transcript
    # this harness cannot open, decode, or find a cwd inside still yields a
    # row — with ``cwd=None`` — rather than being silently dropped. A concrete
    # override must also never read an entire transcript into memory to answer
    # this question; real transcripts run to hundreds of megabytes, and a
    # bounded read is part of the contract, not an incidental optimization.

    def session_transcripts(
        self, workspace: Path | None = None, *, env: dict[str, str] | None = None
    ) -> list[SessionTranscript] | None:
        """Enumerate this harness's on-disk session transcripts, or ``None``.

        Returns TRANSCRIPTS, not "resumable sessions" — the pool this method
        returns may include sessions that are still live. A caller wanting an
        operator-facing recoverable listing must subtract the live set itself
        (using whatever this harness's own live-enumeration seam reports);
        this method makes no liveness judgment of its own.

        ``workspace``, when given, scopes the listing to rows whose extracted
        ``cwd`` is equal to or under ``workspace`` — a SUBTREE test on
        RESOLVED paths, matching :meth:`session_enumerate`'s "rooted under"
        prefix semantics. This is never a match against how this harness's
        store happens to lay directories out on disk: a store's on-disk
        directory-naming scheme is typically a lossy encoding of a path (for
        example, collapsing more than one distinct source character to the
        same output character), so recovering a real path from a directory
        name is ambiguous and MUST NOT be relied on. A row whose ``cwd`` is
        ``None`` is out of scope for any workspace-scoped call, and in scope
        only for the unscoped (``workspace=None``) global call.

        ``env`` overrides the process environment (hermetic tests, and callers
        that already carry an injected env); ``None`` means ``os.environ``.

        Returns ``None`` when the harness has no transcript-store concept at
        all. A concrete override returns ``[]`` for a missing or empty store
        — never ``None`` — and never raises for an individual transcript it
        cannot read or parse; that transcript still yields a row, with
        ``cwd=None``.

        Ordering is UNSPECIFIED at this seam — a caller that needs a
        particular order (for example, most-recently-modified first) must
        sort the result itself rather than rely on the order returned here.
        """
        return None
