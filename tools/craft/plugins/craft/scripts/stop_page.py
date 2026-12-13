"""Publish a stop's full message as a page on the run's camp workspace.

A stop shows the operator its decision and a link; the full message is a static
site published into the workspace's ``sites/`` tree by the outpost
``publish-site`` script. A run placed in the cache belongs to no workspace and
publishes nothing.

The page itself is a ``PageModel``: a title, a ``Decision`` (items and choices, also what a terminal
message is built from) and typed detail sections. ``DesignChangeSection`` (one spec-review design change: options or the
settled quote, the reasoning, the findings behind it, its edits before and after) is one more section kind. ``to_html``
writes it as a self-contained ``index.html``: a header band drawing the route with the model's ``stage`` marked,
the decision in a side panel ahead of every detail section in document order, and a map of every criterion before the
first criteria section; every string is escaped,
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
    """`stage` is where the stop sits on the route (spec, slice, plan): the header trail marks it.
    Empty draws no trail."""

    title: str
    decision: Decision
    sections: tuple = ()
    stage: str = ""


_STATUS_LABELS = {
    "covered": "Covered",
    "partly-covered": "Partly covered",
    "left-for-later": "Left for later",
    "waiting-on-a-check": "Waiting on a check",
    "set-aside": "Set aside",
    "already-done": "Already done",
}

_CSS = """\
:root{--paper:#f6f1e7;--paper-2:#efe8da;--sheet:#fbf8f2;--ink:#201d18;--ink-soft:#4a4338;--muted:#7a705f;
--pine:#2f4a3c;--pine-wash:#e2e8e1;--blaze:#c9572a;--blaze-soft:#e08a5f;--blaze-wash:#f5e1d5;--line:#d8cfbd;
--halt:#9b3426;--sans:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
--serif:Fraunces,"Iowan Old Style",Georgia,"Times New Roman",serif;--mono:ui-monospace,"SF Mono",Menlo,monospace}
@media (prefers-color-scheme:dark){:root{--paper:#1a1f1b;--paper-2:#20271f;--sheet:#232a25;--ink:#ede7db;
--ink-soft:#c9c0b1;--muted:#a59c8d;--pine:#9cc2aa;--pine-wash:#2a3a30;--blaze:#e08a5f;--blaze-soft:#eba57f;
--blaze-wash:#3d2a1f;--line:#38413a;--halt:#e6897a}}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 var(--sans);-webkit-font-smoothing:antialiased}
:focus-visible{outline:2px solid var(--blaze);outline-offset:3px;border-radius:3px}
h1,h2,h3,h4{font-family:var(--serif);font-weight:500;letter-spacing:-.01em;line-height:1.2}
pre,code{font-family:var(--mono);font-size:.85em}
.wrap{max-width:72rem;margin:0 auto;padding:0 1.5rem}
.band{position:relative;background:#2f4a3c;color:#f6f1e7;overflow:hidden}
.band svg{position:absolute;inset:0;width:100%;height:100%;opacity:.22;pointer-events:none}
.band .wrap{position:relative;padding-top:1.4rem;padding-bottom:1.8rem}
.brand{display:flex;align-items:center;gap:.65rem;font-family:var(--serif);font-weight:600;font-size:1.1rem}
.brand i{width:.7rem;height:.7rem;background:#c9572a;border-radius:2px;transform:rotate(45deg);
box-shadow:0 0 0 4px rgba(201,87,42,.3)}
.route{display:grid;grid-template-columns:repeat(4,1fr);margin:1.6rem 0 0;padding:0;list-style:none;position:relative}
.route::before{content:"";position:absolute;left:12.5%;right:12.5%;top:.55rem;
border-top:2px dashed rgba(246,241,231,.45)}
.route li{position:relative;text-align:center;font-size:.85rem;color:rgba(246,241,231,.8)}
.route li::before{content:"";display:block;width:.8rem;height:.8rem;margin:.15rem auto .45rem;border-radius:50%;
background:#f6f1e7}
.route li.next::before{background:#2f4a3c;border:2px solid rgba(246,241,231,.6)}
.route li.here{color:#fff;font-weight:600}
.route li.here::before{width:1rem;height:1rem;margin-top:.05rem;border-radius:2px;transform:rotate(45deg);
background:#c9572a;box-shadow:0 0 0 5px rgba(201,87,42,.35)}
.route small{display:block;font-weight:400;opacity:.8}
.head{padding:2.2rem 0 1.4rem;border-bottom:1px solid var(--line)}
.kicker{color:var(--blaze);font-weight:600;font-size:.95rem;margin:0 0 .6rem}
.head h1{font-size:clamp(1.6rem,3.2vw,2.4rem);margin:0;max-width:34ch;overflow-wrap:anywhere}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 21rem;gap:2.5rem;padding:2rem 0 4rem}
.grid>.panel{grid-column:2;grid-row:1;position:sticky;top:1rem;align-self:start;max-height:calc(100vh - 2rem);
overflow:auto}
.grid>.story{grid-column:1;grid-row:1;min-width:0}
.story section{margin-bottom:2.5rem}
.story section>h2{font-size:1.45rem;margin:0 0 .8rem}
.decision{background:var(--sheet);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.decision h2{font-size:1.6rem;color:var(--pine);margin:0;padding:1rem 1.2rem .9rem;background:var(--pine-wash)}
.decision h3{font-size:1rem;margin:0;padding:.9rem 1.2rem 0}
.decision ul{list-style:none;margin:0;padding:.9rem 1.2rem;display:grid;gap:.5rem;font-size:.9rem}
.decision-items{border-bottom:1px solid var(--line)}
.decision-items li{position:relative;padding-left:1.1rem;overflow-wrap:anywhere}
.decision-items li::before{content:"";position:absolute;left:0;top:.55rem;width:.5rem;height:.5rem;border-radius:50%;
background:var(--blaze)}
.decision-items li.lead{padding-left:0;font-weight:600;margin-top:.3rem}
.decision-items li.lead::before{display:none}
.decision-items li.sub{margin-left:1.1rem}
.decision-items li.sub::before{background:transparent;border:1.5px solid var(--blaze)}
.choices li{border:1px solid var(--line);border-radius:9px;padding:.45rem .75rem;background:var(--paper)}
.item{background:var(--sheet);border:1px solid var(--line);border-radius:12px;padding:.8rem 1rem;margin:0 0 .6rem;
overflow-wrap:anywhere}
.item p{margin:.2rem 0}
.item strong{font-family:var(--serif);font-weight:500;font-size:1.05rem}
.planned-task strong,.worker-call strong{display:block}
.planned-task span,.worker-call span,.cost{color:var(--ink-soft);font-size:.93rem}
.note{background:var(--pine-wash);border-color:transparent}
.trail{position:relative;margin:0;padding:0 0 0 2.4rem;list-style:none}
.trail::before{content:"";position:absolute;left:.65rem;top:.9rem;bottom:1.4rem;border-left:2px dashed var(--line)}
.trail .item{position:relative}
.trail .item::before{content:"";position:absolute;left:-2.15rem;top:1.05rem;width:.9rem;height:.9rem;border-radius:50%;
background:var(--paper);border:2px solid var(--pine)}
.badge{display:inline-block;border-radius:999px;padding:.05rem .6rem;margin-right:.6rem;font-size:.75rem;
font-weight:600;background:var(--paper-2);color:var(--ink-soft);white-space:nowrap}
.badge-already-done{background:var(--pine-wash);color:var(--pine)}
.badge-covered,.badge-partly-covered,.badge-open{background:var(--blaze-wash);color:var(--blaze)}
.disposition h3{font-size:1.05rem;margin:.9rem 0 .5rem;text-transform:capitalize}
.disposition-open .critical{border-left:4px solid var(--halt)}
.parked-question ul{list-style:none;padding:0;margin:.4rem 0 0;display:grid;gap:.3rem}
.parked-question li{background:var(--paper-2);border-radius:8px;padding:.4rem .65rem}
.option{font-weight:600}
.design-change{background:var(--sheet);border:1px solid var(--line);border-radius:12px;padding:.4rem 1.1rem 1rem}
.design-change>div{margin:.75rem 0}.design-change h3{font-size:1.05rem;margin:.6rem 0 .3rem}
.design-change h4{font-size:.85rem;margin:.4rem 0 .2rem;color:var(--muted);font-family:var(--sans);font-weight:600}
.design-option{background:var(--paper)}
.quote{border-left:3px solid var(--blaze-soft);margin:.25rem 0;padding-left:.75rem;font-style:italic}
.edit-before,.edit-after{white-space:pre-wrap;margin:.25rem 0;padding:.5rem .7rem;border-radius:8px;
overflow-wrap:anywhere}
.edit-before{background:var(--blaze-wash)}.edit-after{background:var(--pine-wash)}
.criteria-map .legend{display:flex;flex-wrap:wrap;gap:1rem;font-size:.85rem;color:var(--muted);margin:0 0 1rem}
.legend span{display:inline-flex;align-items:center;gap:.4rem}
.map-row{display:grid;grid-template-columns:11rem 1fr;gap:1rem;align-items:center;padding:.2rem 0}
.map-label{font-size:.9rem;color:var(--ink-soft);overflow-wrap:anywhere}
.map-marks{display:flex;flex-wrap:wrap;gap:.3rem}
.mark{display:inline-block;width:.9rem;height:.9rem;border-radius:2px;border:1.5px solid var(--line);
background:var(--sheet)}
.mark-already-done{background:var(--pine);border-color:var(--pine)}
.mark-covered,.mark-partly-covered{background:var(--blaze);border-color:var(--blaze);transform:rotate(45deg) scale(.85)}
.mark-partly-covered{background:var(--blaze-wash)}
.mark-waiting-on-a-check{border:1.5px dashed var(--blaze)}
.mark-set-aside{background:var(--paper-2);border-style:dotted}
@media (max-width:960px){.grid{grid-template-columns:1fr}.grid>.panel,.grid>.story{grid-column:1;grid-row:auto}
.grid>.panel{position:static;max-height:none}}
@media (max-width:560px){.route small{display:none}.map-row{grid-template-columns:1fr;gap:.2rem}}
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
    return '<ol class="trail">' + "".join(
        f'<li class="item planned-task"><strong>{_text(t.name)}</strong> <span>{_text(t.detail)}</span></li>'
        for t in section.tasks) + "</ol>"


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


def _item_kind(value) -> str:
    """How a decision line sits in the panel: a "- " line belongs to the lead line above it, a line ending in a colon
    leads the lines below it, and any other line stands alone."""
    text = _plain(value).strip()
    return "sub" if text.startswith("- ") else "lead" if text.endswith(":") else "point"


def _decision(decision: Decision) -> str:
    parts = ['<section class="decision"><h2>Your call</h2>']
    if decision.items:
        rows = "".join(f'<li class="{_item_kind(i)}">{_item(i)}</li>' for i in decision.items)
        parts.append(f'<ul class="decision-items">{rows}</ul>')
    if decision.choices:
        parts.append("<h3>Reply with</h3>" + _list("ul", [_text(c) for c in decision.choices], "choices"))
    parts.append("</section>")
    return "".join(parts)


ROUTE = (("spec", "Spec", "Ready"), ("slice", "Slice", "Chosen"), ("plan", "Plan", "Approved"),
         ("execute", "Execute", "Built"))
_KICKERS = {"spec": "Spec review waiting on you", "slice": "Slice proposed for your call",
            "plan": "Plan ready for your call"}
_TOPO = (
    '<svg viewBox="0 0 820 260" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
    '<g fill="none" stroke="#f6f1e7" stroke-width="1.1">'
    '<path d="M-40 40 C 160 0, 320 100, 520 50 S 880 0, 900 60"/>'
    '<path d="M-40 90 C 160 50, 330 150, 520 100 S 880 50, 900 110"/>'
    '<path d="M-40 140 C 180 100, 340 200, 540 150 S 880 100, 900 160"/>'
    '<path d="M-40 190 C 180 150, 360 250, 560 200 S 880 150, 900 210"/>'
    '<path d="M-40 240 C 200 200, 380 300, 580 250 S 880 200, 900 260"/></g></svg>'
)
_MAP_LEGEND = (("already-done", "Already done"), ("covered", "This slice"), ("partly-covered", "This slice, partly"),
               ("waiting-on-a-check", "Waiting on a check"), ("left-for-later", "Left for later"),
               ("set-aside", "Set aside"))


def _route(stage: str) -> str:
    """The route as a trail: stages before `stage` done, `stage` here, the rest next; no stage, no trail."""
    names = [name for name, _, _ in ROUTE]
    if stage not in names:
        return ""
    at = names.index(stage)
    rows = []
    for i, (name, label, done) in enumerate(ROUTE):
        state, note = ("done", done) if i < at else ("here", "Waiting on you") if i == at else ("next", "Next")
        rows.append(f'<li class="{state}" data-stage="{name}">{label}<small>{note}</small></li>')
    return '<ol class="route" aria-label="Where this stop sits on the route">' + "".join(rows) + "</ol>"


def _criteria_map(sections) -> str:
    """Every criterion of every criteria section as one mark, a row per section, so the whole spec reads at a glance."""
    rows = []
    for s in sections:
        marks = "".join(
            f'<span class="mark mark-{_slug_class(c.status)}" title="{_text(c.text)}" role="img" '
            f'aria-label="{_text(_status_label(c.status))}: {_text(c.text)}"></span>' for c in s.criteria)
        rows.append(f'<div class="map-row" data-heading="{_text(s.heading)}"><span class="map-label">'
                    f'{_text(s.heading)}</span><span class="map-marks">{marks}</span></div>')
    used = {_slug_class(c.status) for s in sections for c in s.criteria}
    legend = "".join(f'<span><i class="mark mark-{status}"></i>{label}</span>'
                     for status, label in _MAP_LEGEND if status in used)
    return (f'<section class="criteria-map"><h2>Where this leaves the spec</h2><p class="legend">{legend}</p>'
            f'{"".join(rows)}</section>')


def _details(sections) -> str:
    criteria = [s for s in sections if isinstance(s, CriteriaSection) and s.criteria]
    out, mapped = [], False
    for s in sections:
        if not mapped and s in criteria:
            out.append(_criteria_map(criteria))
            mapped = True
        out.append(_detail(s))
    return "".join(out)


def to_html(model: PageModel, folder) -> Path:
    """Write the page as folder/index.html and return that path. A pine header band carries the route with the
    model's stage marked; the decision sits in a side panel that stays in view and comes ahead of every detail
    section in document order (and on top on a narrow screen); a map of every criterion precedes the first
    criteria section. The page loads nothing from outside: fonts fall back to the system's faces."""
    title = _text(model.title)
    kicker = _KICKERS.get(model.stage, "")
    kicker = f'<p class="kicker">{kicker}</p>' if kicker else ""
    page = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{_CSS}</style></head><body>"
        f'<header class="band">{_TOPO}<div class="wrap"><div class="brand"><i></i>trailhead</div>'
        f'{_route(model.stage)}</div></header>'
        f'<div class="wrap"><div class="head">{kicker}<h1>{title}</h1></div>'
        f'<main class="grid"><div class="panel">{_decision(model.decision)}</div>'
        f'<div class="story">{_details(model.sections)}</div></main></div></body></html>\n'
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
