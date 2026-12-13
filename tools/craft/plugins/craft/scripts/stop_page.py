"""Publish a stop's full message as a page on the run's camp workspace.

A stop shows the operator its decision and a link; the full message is a static
site published into the workspace's ``sites/`` tree by the outpost
``publish-site`` script. A run placed in the cache belongs to no workspace and
publishes nothing.

The page itself is a ``PageModel``: a title, a ``Decision`` (items and choices, also what a terminal
message is built from) and typed detail sections. ``DesignChangeSection`` (one spec-review design change: options or the
settled quote, the reasoning, the findings behind it, its edits before and after) is one more section kind. ``to_html``
writes it as a self-contained ``index.html`` with the decision ahead of every detail section; every string is escaped,
credential-shaped text is redacted, control and bidi characters are dropped, and an empty section is left out.

``publish`` returns ``Published`` (the link and the publisher's caveat lines,
as plain text with control and bidi characters dropped) or ``NotPublished`` carrying one fixed reason code:
``publisher-missing``, ``publish-failed``, ``publish-timed-out`` or ``no-link``.
The publisher's stdout is data: only a first line of the shape
``http://127.0.0.1:<port>/...`` is taken as the link, and its stderr never
reaches the result.
"""

from __future__ import annotations

import html
import re
import shlex
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from criterion_gate import scrub_credential_shaped  # noqa: E402

PUBLISHER_RELATIVE = Path("outpost") / "skills" / "publish-site" / "publish_site.py"
NO_WORKSPACE = "none"

_LINK_RE = re.compile(r"http://127\.0\.0\.1:[0-9]{1,5}/[\x21-\x7e]*")
MAX_CAVEATS = 5
MAX_CAVEAT_CHARS = 300
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


@dataclass(frozen=True)
class Published:
    link: str
    caveats: tuple[str, ...]


@dataclass(frozen=True)
class NotPublished:
    reason: str


def workspace_of(run) -> Path | None:
    """The camp workspace directory the run belongs to, or None for a run placed in the cache."""
    if run.state.opened["workspace"] == NO_WORKSPACE:
        return None
    return Path(run.root).resolve().parent.parent


def find_publisher(scripts_dir: Path | None = None) -> Path | None:
    """The publish-site script in the plugins tree holding this scripts directory's craft plugin, or None."""
    scripts = Path(__file__).resolve().parent if scripts_dir is None else Path(scripts_dir)
    found = scripts.parent.parent / PUBLISHER_RELATIVE
    return found if found.is_file() else None


def _slug(runid: str, step: str, seq: int) -> str:
    return f"craft-{runid}-{step}-{seq}".lower()


def _plain(value) -> str:
    """value as terminal-safe text: control and format characters (bidi included) dropped, nothing escaped."""
    return "".join(ch for ch in str(value) if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf"))


def _caveats(lines: list[str]) -> tuple[str, ...]:
    cleaned = [line for line in (_plain(line).strip() for line in lines) if line]
    if len(cleaned) > MAX_CAVEATS:
        omitted = len(cleaned) - (MAX_CAVEATS - 1)
        cleaned = [*cleaned[:MAX_CAVEATS - 1], f"\u2026 ({omitted} more lines not shown)"]
    return tuple(line if len(line) <= MAX_CAVEAT_CHARS else line[:MAX_CAVEAT_CHARS - 1] + "\u2026"
                 for line in cleaned)


def publish(folder, runid: str, step: str, seq: int, workspace, publisher, *,
            runner=subprocess.run, timeout: float = 60, env=None) -> Published | NotPublished:
    """Publish folder as a workspace site named for the run, step and seq, replacing an earlier publish of it."""
    if publisher is None or not Path(publisher).is_file():
        return NotPublished("publisher-missing")
    argv = [sys.executable, str(publisher), str(folder), _slug(runid, step, seq),
            "--workspace-path", str(workspace), "--overwrite"]
    try:
        done = runner(argv, capture_output=True, text=True, timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired:
        return NotPublished("publish-timed-out")
    except OSError:
        return NotPublished("publish-failed")
    if done.returncode != 0:
        return NotPublished("publish-failed")
    lines = (done.stdout or "").splitlines()
    if not lines or not _LINK_RE.fullmatch(lines[0]):
        return NotPublished("no-link")
    return Published(lines[0], _caveats(lines[1:]))


@dataclass(frozen=True)
class Decision:
    items: tuple[str, ...]
    choices: tuple[str, ...]


@dataclass(frozen=True)
class Criterion:
    text: str
    status: str


@dataclass(frozen=True)
class CriteriaSection:
    heading: str
    criteria: tuple[Criterion, ...]


@dataclass(frozen=True)
class PlannedTask:
    name: str
    detail: str


@dataclass(frozen=True)
class TasksSection:
    heading: str
    tasks: tuple[PlannedTask, ...]


@dataclass(frozen=True)
class WorkerCall:
    call: str
    reason: str


@dataclass(frozen=True)
class CallsSection:
    heading: str
    calls: tuple[WorkerCall, ...]


@dataclass(frozen=True)
class Critical:
    text: str
    disposition: str


@dataclass(frozen=True)
class CriticalSection:
    heading: str
    criticals: tuple[Critical, ...]


@dataclass(frozen=True)
class Option:
    label: str
    cost: str


@dataclass(frozen=True)
class ParkedQuestion:
    question: str
    options: tuple[Option, ...]


@dataclass(frozen=True)
class QuestionsSection:
    heading: str
    questions: tuple[ParkedQuestion, ...]


@dataclass(frozen=True)
class NoteSection:
    heading: str
    text: str


@dataclass(frozen=True)
class DesignOption:
    label: str
    cost: str
    recommended: bool


@dataclass(frozen=True)
class DesignFinding:
    lens: str
    severity: str
    text: str


@dataclass(frozen=True)
class DesignEdit:
    before: str
    after: str


@dataclass(frozen=True)
class DesignChangeSection:
    """One design change of a spec review: `heading` is its numbered title, `number` the number the message shows."""

    heading: str
    number: int
    kind: str
    quote: str
    options: tuple[DesignOption, ...]
    recommendation: str
    reason: str
    reasoning: str
    findings: tuple[DesignFinding, ...]
    edits: tuple[DesignEdit, ...]


@dataclass(frozen=True)
class EditsSection:
    """Drafted edits to the spec, each shown before and after."""

    heading: str
    edits: tuple[DesignEdit, ...]


@dataclass(frozen=True)
class PageModel:
    title: str
    decision: Decision
    sections: tuple = ()


_STATUS_LABELS = {
    "covered": "Covered",
    "partly-covered": "Partly covered",
    "left-for-later": "Left for later",
    "waiting-on-a-check": "Waiting on a check",
    "set-aside": "Set aside",
    "already-done": "Already done",
}

_CSS = """\
body{font:16px/1.5 system-ui,sans-serif;max-width:60rem;margin:0 auto;padding:1rem;color:#1a1a1a;background:#fff}
h1{font-size:1.6rem}h2{font-size:1.25rem;margin-top:2rem}
.decision{border:2px solid #1a4f8b;border-radius:6px;padding:.5rem 1rem;background:#eef4fb}
.detail{border-top:1px solid #ccc}
.item{margin:.5rem 0;padding:.25rem .5rem;border-left:3px solid #999}
.badge{display:inline-block;border:1px solid #555;border-radius:4px;padding:0 .4rem;margin-right:.5rem;
font-size:.85rem;font-weight:600}
.disposition{margin:.5rem 0}
.cost{color:#444}
.design-change>div{margin:.75rem 0}.design-change h3{font-size:1.05rem;margin:.5rem 0 .25rem}
.quote{border-left:3px solid #999;margin:.25rem 0;padding-left:.75rem;font-style:italic}
.edit-before,.edit-after{white-space:pre-wrap;margin:.25rem 0;padding:.25rem .5rem;border-radius:4px}
.edit-before{background:#fbeaea}.edit-after{background:#eaf6ea}
@media (prefers-color-scheme:dark){.edit-before{background:#3a2020}.edit-after{background:#1f3320}}
@media (prefers-color-scheme:dark){body{color:#eee;background:#161616}.decision{background:#14263a}.cost{color:#bbb}}
"""


def _text(value) -> str:
    """value as HTML-safe text: control and format characters (bidi included) dropped, markup escaped."""
    return html.escape(scrub_credential_shaped(_plain(value)), quote=True)


def _slug_class(value) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _text(value).lower()).strip("-") or "unknown"


def _status_label(status: str) -> str:
    return _STATUS_LABELS.get(status, str(status).replace("-", " ").capitalize())


def _list(tag: str, rows: list[str], cls: str = "") -> str:
    attr = f' class="{cls}"' if cls else ""
    return f"<{tag}{attr}>" + "".join(f"<li>{row}</li>" for row in rows) + f"</{tag}>"


def _criteria(section: CriteriaSection) -> str:
    return "".join(
        f'<div class="item criterion"><span class="badge badge-{_slug_class(c.status)}">'
        f'{_text(_status_label(c.status))}</span>{_text(c.text)}</div>' for c in section.criteria)


def _tasks(section: TasksSection) -> str:
    return "".join(
        f'<div class="item planned-task"><strong>{_text(t.name)}</strong> <span>{_text(t.detail)}</span></div>'
        for t in section.tasks)


def _calls(section: CallsSection) -> str:
    return "".join(
        f'<div class="item worker-call"><strong>{_text(c.call)}</strong> <span>{_text(c.reason)}</span></div>'
        for c in section.calls)


def _criticals(section: CriticalSection) -> str:
    groups: dict[str, list[Critical]] = {}
    for c in section.criticals:
        groups.setdefault(c.disposition, []).append(c)
    out = []
    for disposition in groups:
        name = _text(disposition)
        rows = "".join(f'<div class="item critical">{_text(c.text)}</div>' for c in groups[disposition])
        out.append(f'<div class="disposition disposition-{_slug_class(disposition)}" '
                   f'data-disposition="{name}"><h3>{name}</h3>{rows}</div>')
    return "".join(out)


def _questions(section: QuestionsSection) -> str:
    out = []
    for q in section.questions:
        options = _list("ul", [f'<span class="option">{_text(o.label)}</span> '
                               f'<span class="cost">{_text(o.cost)}</span>' for o in q.options])
        out.append(f'<div class="item parked-question"><p>{_text(q.question)}</p>{options}</div>')
    return "".join(out)


def _note(section: NoteSection) -> str:
    lines = (line.strip() for line in _text(section.text).splitlines())
    return '<div class="item note">' + "".join(f"<p>{line}</p>" for line in lines if line) + "</div>"


def _design_options(section: DesignChangeSection) -> str:
    parts = []
    if section.quote:
        parts.append(f'<h3>What the spec settles</h3><blockquote class="quote">{_text(section.quote)}</blockquote>')
    if section.options:
        rows = "".join(
            f'<div class="item design-option">{_badge(o.recommended)}<strong>{_text(o.label)}</strong> '
            f'<span class="cost">{_text(o.cost)}</span></div>' for o in section.options)
        parts.append(f"<h3>Options</h3>{rows}")
    return f'<div class="design-options">{"".join(parts)}</div>' if parts else ""


def _badge(recommended: bool) -> str:
    return '<span class="badge">Recommended</span>' if recommended else ""


def _design_reasoning(section: DesignChangeSection) -> str:
    parts = ["<h3>Recommendation</h3>", f"<p>{_text(section.recommendation)}</p>",
             f"<p>Reason: {_text(section.reason)}</p>"]
    if section.reasoning:
        parts += ["<h3>Full reasoning</h3>"] + [f"<p>{line}</p>" for line in
                                                (x.strip() for x in _text(section.reasoning).splitlines()) if line]
    return f'<div class="design-reasoning">{"".join(parts)}</div>'


def _design_findings(section: DesignChangeSection) -> str:
    if not section.findings:
        return ""
    rows = "".join(
        f'<div class="item finding"><span class="badge">{_text(f.severity)}</span><strong>{_text(f.lens)}</strong> '
        f"<span>{_text(f.text)}</span></div>" for f in section.findings)
    return f'<div class="design-findings"><h3>Findings behind this change</h3>{rows}</div>'


def _edit_rows(edits: tuple[DesignEdit, ...]) -> str:
    return "".join(
        f'<div class="item edit"><h4>Before</h4><pre class="edit-before">{_text(e.before)}</pre>'
        f'<h4>After</h4><pre class="edit-after">{_text(e.after)}</pre></div>' for e in edits)


def _design_edits(section: DesignChangeSection) -> str:
    if not section.edits:
        return ""
    return f'<div class="design-edits"><h3>Edits to the spec, before and after</h3>{_edit_rows(section.edits)}</div>'


def _edits(section: EditsSection) -> str:
    return _edit_rows(section.edits)


def _design_change(section: DesignChangeSection) -> str:
    inner = (_design_options(section) + _design_reasoning(section) + _design_findings(section)
             + _design_edits(section))
    return f'<div class="design-change" data-number="{int(section.number)}">{inner}</div>'


_SECTIONS = (
    (CriteriaSection, "criteria", "criteria", _criteria),
    (TasksSection, "tasks", "tasks", _tasks),
    (CallsSection, "calls", "calls", _calls),
    (CriticalSection, "criticals", "criticals", _criticals),
    (QuestionsSection, "questions", "questions", _questions),
    (NoteSection, "text", "note", _note),
    (DesignChangeSection, "heading", "design-change", _design_change),
    (EditsSection, "edits", "edits", _edits),
)


def _detail(section) -> str:
    for kind, field, name, render in _SECTIONS:
        if isinstance(section, kind):
            if not getattr(section, field):
                return ""
            return (f'<section class="detail detail-{name}"><h2>{_text(section.heading)}</h2>'
                    f'{render(section)}</section>')
    raise TypeError(f"unknown section: {type(section).__name__}")


_FINGERPRINT_ITEM = re.compile(r"\s*Wording fingerprint: [0-9a-f]{64}")


def _item(value) -> str:
    """A decision item as HTML-safe text. The one item that is only a wording fingerprint, which the stop's script
    computed and the operator needs to read as it is, skips the credential scrub; every other item keeps it."""
    text = _plain(value)
    return html.escape(text, quote=True) if _FINGERPRINT_ITEM.fullmatch(text) else _text(text)


def _decision(decision: Decision) -> str:
    parts = ['<section class="decision"><h2>Decision</h2>']
    if decision.items:
        parts.append(_list("ul", [_item(i) for i in decision.items], "decision-items"))
    if decision.choices:
        parts.append("<h3>Choices</h3>" + _list("ul", [_text(c) for c in decision.choices], "choices"))
    parts.append("</section>")
    return "".join(parts)


def to_html(model: PageModel, folder) -> Path:
    """Write the page as folder/index.html, the decision ahead of every detail section; return that path."""
    title = _text(model.title)
    details = "".join(_detail(s) for s in model.sections)
    page = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{_CSS}</style></head>"
        f"<body><main><h1>{title}</h1>{_decision(model.decision)}{details}</main></body></html>\n"
    )
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "index.html"
    target.write_text(page, encoding="utf-8")
    return target


FALLBACK_LEAD = "If the link does not open, print the full message in the terminal with: "


def fallback_line(terminal_command) -> str:
    """The one line shown under a link, naming the command that prints the full message in the terminal."""
    command = terminal_command if isinstance(terminal_command, str) else shlex.join(map(str, terminal_command))
    return "".join(ch for ch in FALLBACK_LEAD + command if unicodedata.category(ch) not in ("Cc", "Cf"))


def _terminal_message(model: PageModel, published: Published, terminal_command) -> str:
    decision = model.decision
    lines = [_plain(model.title), *map(_plain, decision.items), *map(_plain, decision.choices),
             published.link, *published.caveats, fallback_line(terminal_command)]
    return "\n".join(lines) + "\n"


def _publish_folder(model: PageModel, run, workspace, publisher, runner, timeout, env, temp_root):
    try:
        with tempfile.TemporaryDirectory(dir=temp_root, prefix="stop-page-") as folder:
            to_html(model, folder)
            return publish(folder, run.runid, run.state.step, run.state.seq, workspace, publisher,
                           runner=runner, timeout=timeout, env=env)
    except OSError:
        return NotPublished("publish-failed")


def deliver(model: PageModel, full_message: str, run, terminal_command, *, runner=subprocess.run,
            publisher=None, temp_root=None, timeout: float = 60, env=None) -> str:
    """The message a stop prints: the decision, the page link and the publisher's caveats when the page
    published, else a first-line notice naming why (a fixed reason code, or that the run is outside a
    workspace) followed by full_message unchanged.

    The page is built in a private temporary directory removed on every path. A publish problem never
    raises. terminal_command is the argv (or ready-quoted string) that prints full_message in the terminal;
    publisher defaults to the craft plugin's sibling publish-site script.
    """
    workspace = workspace_of(run)
    if workspace is None:
        return f"No page published: this run is outside a workspace. The full message follows.\n{full_message}"
    if publisher is None:
        publisher = find_publisher()
    result = _publish_folder(model, run, workspace, publisher, runner, timeout, env, temp_root)
    if isinstance(result, NotPublished):
        return f"No page published ({result.reason}). The full message follows.\n{full_message}"
    return _terminal_message(model, result, terminal_command)
