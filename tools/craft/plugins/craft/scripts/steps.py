#!/usr/bin/env python3
"""A ritual's step file: loaded, validated, and refused before any run starts when malformed.

    steps.py FILE            print the validated structure as JSON (exit 0)

The file is JSON: {"ritual": NAME (optional), "steps": [STEP, ...]}. The first step is where a run starts.
A step is an object with a `name`, a `kind` and the fields its kind takes:

    worker   agent (a craft agent name), procedure (the plugin-relative paths of the files the worker is handed
             to follow: each a relative path, no `..`, a regular file that is not a symlink and stays inside
             the plugin root; at least one), outcomes, success (the outcomes that count as success), requires
             (success outcome -> the evidence claims it needs; optional), files (success outcome -> the file
             names its report must leave in the attempt folder, each a regular file and, for a .json name, one
             JSON object; optional), file_keys (a .json file name -> the keys it must hold as non-empty strings;
             the file must be named in `files`; optional), file_checks (a .json file name -> the name of a module
             in the scripts directory whose `check_file(path)` judges the file: None when it holds, or
             (reason-code, reason) when it does not; the file must be named in `files`; optional), tools (the
             most tools the agent may hold; optional), inputs (the file names in the run directory the worker is
             handed to read; optional, but required of a worker whose agent holds WebFetch or WebSearch, and then
             each must be a web-safe name, one that carries no record or vault text: `web-tool-inputs-undeclared`
             and `web-tool-vault-input` otherwise, so a page the worker fetches can never reach text it could carry
             out in a URL)
             A worker step may instead be a group: `branches`, a non-empty list of {name, agent, procedure,
             tools (optional), inputs (optional)} objects, in place of the step-level agent, procedure and tools (a
             step giving
             both is refused `branches-with-step-worker-field`). The engine starts one worker per branch in one
             action and the step ends when every branch has a valid report. Outcomes, success, requires, files,
             file_keys and file_checks are the step's and apply to every branch alike. A branch name is
             `[a-z][a-z0-9-]{0,39}` (`bad-branch-name`), not one the engine uses itself (`branch-name-reserved`:
             all, run, script, ask, end, oneoff) and unique in the step (`duplicate-branch`); each branch's agent
             and procedure pass the same checks as a single worker's. Two branches naming one agent are refused
             `branches-share-agent` (the worker guard judges a worker by its role, so one role must own one branch).
             on_failure (the name of another step: when this step's failed attempts end its retries, the run goes
             on to that step instead of parking `second-failure`; optional, on a single worker only, so a group
             step or any other kind is refused `on-failure-on-group` or `on-failure-not-worker`, and a name that
             is no step `on-failure-unknown-step`, the step's own name `on-failure-self`, which would loop the run
             on one step without end; the named step counts as reachable)
    script   script, outcomes, item_limit (a loop only: the most consecutive `item` outcomes before the run is
             parked `loop-cap`, an integer 1 to 100, never a boolean; the engine-wide 20 when absent)
    ask      outcomes, render (a script that renders the ask's message; optional), form (`questions`: the
             render script prints one JSON object holding the message and 1 to 4 questions of 2 to 4 options
             each, which run_engine.py validates and presents; needs `render`; optional), advisor (an object
             {agent, procedure, tools (optional), inputs (optional), kind (optional), says (optional)} whose agent
             and procedure pass the same checks as a group
             step's branch: the stop advisor the engine starts on the step's `advisor` branch before the
             operator sees the stop. `kind` says what kind of decision the stop is, one of STOP_KINDS:
             `direction` (it sets the direction of the work), `judgment` (the default) or `routing` (a
             mechanical stop), refused `unknown-advisor-kind` otherwise; `says` is the one line the session
             says while the advisor works. An advisor that gives only `kind` and `says` takes DEFAULT_ADVISOR's
             agent, procedure and tools; optional)
    end      nothing further

`outcomes` maps an outcome name to the name of the step it leads to. A loop is a script step with an `item`
outcome (back into the loop body) and a `none` outcome (past the loop). Values are plain names: a variable,
template, condition or expression is refused, and so is any harness name (the registry's names and aliases,
injected as `harness_names`; the CLI reads them from `trailhead worker harnesses --json`).

A worker step may not name an agent whose definition can start another agent. Only the `tools:` line of the
agent file is read, and it fails closed: no frontmatter, an unterminated one, or no `tools:` key is refused,
because an agent with no `tools:` line inherits every tool, `Agent` included. So is a `tools:` line that is
not one plain comma list: an empty one (`agent-tools-empty`), a block list or a folded or literal scalar
(`agent-tools-block`), one holding a `#` (`agent-tools-comment`), and a second `tools:` key
(`agent-tools-duplicate`). A worker step that declares
`tools` (a list of tool names, the most its agent may hold) is refused `agent-tool-not-declared` when the agent's
`tools:` line grants anything outside that list, so a write-free role cannot be handed a shell by editing its
definition; the same fail-closed reading applies.

load_steps(path, *, agents_dir, harness_names) returns
    {"ritual": str | None, "start": str,
    "steps": {name: {"name", "kind", "agent", "procedure", "script", "render", "form", "tools", "inputs", "branches",
                      "outcomes", "success", "requires", "files", "file_keys", "file_checks", "item_limit",
                      "on_failure", "advisor"}}}
in file order (`branches` is a list of {"name", "agent", "procedure", "tools", "inputs"} for a group step, with the
step's
own agent, procedure and tools None, and None for any other step; `advisor` is {"name": "advisor", "agent",
"procedure", "tools", "inputs", "kind", "says"} for an ask that declares one, else None), with a field a kind does not take (or a step
leaves out) set to None (`outcomes`, `requires` and
`files` to {}, `success` to []), or raises StepFileError(code, step, field, message); step is None for a
file-level refusal.

Exit codes: 0 loaded; 1 the file is refused; 2 it could not be checked (usage, or the harness names could
not be read). Every refusal prints `steps.py: reason-code: <code> (step S, field F)` on stderr.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path, PureWindowsPath

PROG = "steps.py"
DEFAULT_AGENTS_DIR = Path(__file__).resolve().parent.parent / "agents"
SCRIPTS_DIR = Path(__file__).resolve().parent
_CHECK_MODULE = re.compile(r"[a-z][a-z0-9_]{0,63}")

KINDS = ("worker", "script", "ask", "end")
_KIND_FIELDS = {
    "worker": {
        "agent",
        "procedure",
        "outcomes",
        "success",
        "requires",
        "files",
        "file_keys",
        "file_checks",
        "tools",
        "inputs",
        "branches",
        "on_failure",
    },
    "script": {"script", "outcomes", "item_limit"},
    "ask": {"outcomes", "render", "form", "advisor"},
    "end": set(),
}
_REQUIRED = {
    "worker": ("outcomes", "success"),
    "script": ("script", "outcomes"),
    "ask": ("outcomes",),
    "end": (),
}
_ALL_FIELDS = {"name", "kind"}.union(*_KIND_FIELDS.values())
_CONDITION_KEYS = {"if", "when", "expr"}
_TOP_KEYS = {"ritual", "steps"}
_EXPRESSION = re.compile(r"\$\{|\{\{|\$\(|\$[A-Za-z_]|==|!=|&&|\|\||>=|<=|=>")
_AGENT_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_CLAIM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,59}$")
_TOOL_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_BRANCH_NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
RESERVED_BRANCH_NAMES = ("all", "run", "script", "ask", "end", "oneoff", "advisor")
ADVISOR_BRANCH = "advisor"
_BRANCH_KEYS = {"name", "agent", "procedure", "tools", "inputs"}
WEB_TOOLS = ("WebFetch", "WebSearch")
WEB_SAFE_INPUTS = ("prior-art-inputs.json",)


def _defines_check_file(path: Path) -> bool:
    """Whether `path` is a regular script file that defines a top-level `check_file`, read as text, never run."""
    if path.is_symlink() or not path.is_file():
        return False
    try:
        return re.search(r"^def check_file\(", path.read_text(encoding="utf-8"), re.M) is not None
    except (OSError, UnicodeDecodeError):
        return False


class StepFileError(Exception):
    def __init__(self, code: str, step: str | None, field: str | None, message: str):
        super().__init__(message)
        self.code, self.step, self.field, self.message = code, step, field, message


class HarnessNamesUnavailable(Exception):
    """The harness names could not be read, so a file cannot be checked for them."""


class AgentDefinitionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def agent_tools(path: Path) -> list[str]:
    """The tools named on the agent file's `tools:` line; refuses (AgentDefinitionError) when it cannot say."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        raise AgentDefinitionError("unknown-agent", f"no agent definition at {path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise AgentDefinitionError("agent-unreadable", f"cannot read {path}: {exc}") from None
    if not lines or lines[0].strip() != "---":
        raise AgentDefinitionError("agent-unreadable", f"{path} has no frontmatter")
    try:
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        raise AgentDefinitionError("agent-unreadable", f"{path} has an unterminated frontmatter") from None
    front = lines[1:end]
    if any(re.match(r"""^["']tools["']\s*:""", line) for line in front):
        raise AgentDefinitionError("agent-tools-quoted-key", f"{path}: a quoted tools key is not read")
    found = [i for i, line in enumerate(front) if re.match(r"^tools:", line)]
    if not found:
        raise AgentDefinitionError("agent-tools-missing", f"{path} has no tools: line, so it inherits every tool")
    if len(found) > 1:
        raise AgentDefinitionError("agent-tools-duplicate", f"{path} has more than one tools: line")
    i = found[0]
    raw = front[i][len("tools:") :].strip()
    if "#" in raw:
        raise AgentDefinitionError("agent-tools-comment", f"{path}: the tools: line holds a #, which is not read")
    following = next((line for line in front[i + 1 :] if line.strip()), "")
    if raw[:1] in ("|", ">") or following[:1] in (" ", "\t") or following.startswith("- "):
        raise AgentDefinitionError("agent-tools-block", f"{path}: tools is a block list or scalar, not one line")
    if raw.startswith("[") != raw.endswith("]"):
        raise AgentDefinitionError("agent-tools-unclosed", f"{path}: the tools: flow list is not closed on its line")
    listed = [t.strip().strip("'\"") for t in raw.strip("[]").split(",") if t.strip()]
    if not listed:
        raise AgentDefinitionError("agent-tools-empty", f"{path}: the tools: line names no tool")
    return listed


def tool_name(entry: str) -> str:
    """The tool an entry of a `tools:` line names: the text before any argument list, however it is spaced."""
    return entry.split("(")[0].strip()


def agent_can_start_agent(path: Path) -> bool:
    """True when the agent file's `tools:` line lists `Agent` or its older name `Task`; refuses
    (AgentDefinitionError) when it cannot say."""
    return any(tool_name(t) in ("Agent", "Task") for t in agent_tools(path))


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from _strings(v)


def _harness_pattern(names):
    if not names:
        return None
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z0-9])(?:{alt})(?![A-Za-z0-9])", re.IGNORECASE)


def _scan(value, step, field, harness):
    for s in _strings(value):
        if _EXPRESSION.search(s):
            raise StepFileError(
                "forbidden-value", step, field, f"{s!r} holds a variable, template, condition or expression"
            )
        if harness and harness.search(s):
            raise StepFileError("harness-name", step, field, f"{s!r} names a harness; a ritual is harness-neutral")


def _need_str(value, step, field):
    if not isinstance(value, str) or not value:
        raise StepFileError("bad-type", step, field, f"{field} must be a non-empty string")


def _check_procedure(value, step, plugin_root):
    if value is None or value == []:
        raise StepFileError("procedure-missing", step, "procedure", "a worker step names the files it is handed")
    if not isinstance(value, list) or not all(isinstance(p, str) and p for p in value):
        raise StepFileError("bad-type", step, "procedure", "procedure must list plugin-relative file paths")
    root = plugin_root.resolve()
    for rel in value:
        if rel.startswith("/") or PureWindowsPath(rel).is_absolute():
            raise StepFileError("procedure-path-absolute", step, "procedure", f"{rel!r} is not plugin-relative")
        if ".." in rel.replace("\\", "/").split("/"):
            raise StepFileError("procedure-path-dotdot", step, "procedure", f"{rel!r} holds a '..' segment")
        path = plugin_root / rel
        if path.is_symlink():
            raise StepFileError("procedure-symlink", step, "procedure", f"{rel!r} is a symlink")
        if not path.resolve().is_relative_to(root):
            raise StepFileError("procedure-outside-plugin", step, "procedure", f"{rel!r} leaves the plugin root")
        if not path.is_file():
            raise StepFileError("procedure-not-a-file", step, "procedure", f"{rel!r} is not a regular file")
    return list(value)


def _check_worker_agent(agent, raw, step, field, agents_dir):
    """Refuse an agent a worker may not name; the tools it declared (a list or None) when it passes. `raw` is the
    object holding the optional `tools` declaration."""
    if not _AGENT_NAME.match(agent):
        raise StepFileError("bad-agent-name", step, field, f"{agent!r} is not a plain agent name")
    declared = raw.get("tools")
    if "tools" in raw and (
        not isinstance(declared, list)
        or not declared
        or not all(isinstance(t, str) and _TOOL_NAME.match(t) for t in declared)
    ):
        raise StepFileError("bad-type", step, "tools", "tools must list tool names")
    try:
        granted = agent_tools(Path(agents_dir) / f"{agent}.md")
    except AgentDefinitionError as exc:
        raise StepFileError(exc.code, step, field, exc.message) from None
    if any(t == "Agent" or t.startswith("Agent(") for t in granted):
        raise StepFileError("agent-can-start-agent", step, field, f"agent {agent!r} can start another agent")
    if declared is not None:
        extra = [t for t in granted if t not in declared]
        if extra:
            raise StepFileError(
                "agent-tool-not-declared",
                step,
                field,
                f"agent {agent!r} grants {', '.join(extra)}, outside the step's declared tools",
            )
    return list(declared) if declared is not None else None


def _check_inputs(raw, step, field, agent, agents_dir):
    """The input file names `raw` declares (a list or None); refuses a worker holding a web tool that declares none
    or any outside WEB_SAFE_INPUTS."""
    declared = raw.get("inputs")
    if "inputs" in raw and (
        not isinstance(declared, list)
        or not declared
        or not all(isinstance(n, str) and _FILE_NAME.match(n) for n in declared)
    ):
        raise StepFileError("bad-type", step, field, "inputs must list run-directory file names")
    held = [t for t in agent_tools(Path(agents_dir) / f"{agent}.md") if t in WEB_TOOLS]
    if held and declared is None:
        raise StepFileError(
            "web-tool-inputs-undeclared", step, field, f"agent {agent!r} holds {', '.join(held)} and declares no inputs"
        )
    if held and any(n not in WEB_SAFE_INPUTS for n in declared):
        unsafe = [n for n in declared if n not in WEB_SAFE_INPUTS]
        raise StepFileError(
            "web-tool-vault-input",
            step,
            field,
            f"agent {agent!r} holds {', '.join(held)} but is handed {', '.join(unsafe)}, which may carry vault text",
        )
    return list(declared) if declared is not None else None


def _check_branches(value, step, plugin_root, agents_dir):
    if not isinstance(value, list) or not value:
        raise StepFileError("bad-type", step, "branches", "branches must be a non-empty list of branch objects")
    owners: dict[str, str] = {}
    for entry in value:
        if isinstance(entry, dict) and isinstance(entry.get("agent"), str):
            first = owners.setdefault(entry["agent"], str(entry.get("name")))
            if first != str(entry.get("name")):
                raise StepFileError(
                    "branches-share-agent",
                    step,
                    f"branches.{entry.get('name')}.agent",
                    f"step {step!r}: branches {first!r} and {entry.get('name')!r} both name agent "
                    f"{entry['agent']!r}; each branch needs its own agent so the worker guard can tell the "
                    "branches' workers apart",
                )
    found, seen = [], set()
    for entry in value:
        if not isinstance(entry, dict):
            raise StepFileError("bad-type", step, "branches", "each branch must be an object")
        for key in entry:
            if key not in _BRANCH_KEYS:
                raise StepFileError("unknown-key", step, "branches", f"unknown branch key {key!r}")
        for key in ("name", "agent", "procedure"):
            if key not in entry:
                raise StepFileError("missing-field", step, "branches", f"a branch needs {key!r}")
        for key in ("name", "agent"):
            _need_str(entry[key], step, f"branches.{key}")
        bname = entry["name"]
        field = f"branches.{bname}.name"
        if not _BRANCH_NAME.match(bname):
            raise StepFileError("bad-branch-name", step, field, f"{bname!r} is not a plain branch name")
        if bname in RESERVED_BRANCH_NAMES:
            raise StepFileError("branch-name-reserved", step, field, f"{bname!r} is a name the engine uses itself")
        if bname in seen:
            raise StepFileError("duplicate-branch", step, field, f"branch {bname!r} appears twice")
        seen.add(bname)
        procedure = _check_procedure(entry["procedure"], step, plugin_root)
        tools = _check_worker_agent(entry["agent"], entry, step, f"branches.{bname}.agent", agents_dir)
        inputs = _check_inputs(entry, step, f"branches.{bname}.inputs", entry["agent"], agents_dir)
        found.append(
            {"name": bname, "agent": entry["agent"], "procedure": procedure, "tools": tools, "inputs": inputs}
        )
    return found


#: What kind of decision a stop is, which sets how its advisor runs (run_engine.py): `direction` sets the direction
#: of the work, `judgment` (the default) weighs a call inside it, `routing` is mechanical (where to go next).
STOP_KINDS = ("direction", "judgment", "routing")
DEFAULT_STOP_KIND = "judgment"
_ADVISOR_KEYS = (_BRANCH_KEYS - {"name"}) | {"kind", "says"}

DEFAULT_ADVISOR = {
    "name": ADVISOR_BRANCH,
    "agent": "stop-advisor",
    "procedure": ["skills/_shared/advisor.md"],
    "tools": ["Read", "Grep", "Glob", "Bash", "Write"],
    "inputs": None,
    "kind": DEFAULT_STOP_KIND,
    "says": None,
}


def advisor_of(step: dict) -> dict | None:
    """The advisor an ask step goes to first: the one it declares, else the shared stop advisor. Every ask step has
    one, so every stop reaches the operator only through the advisor. A declared advisor that names no agent (only
    `kind` and `says`, as a step file may give it) is the shared stop advisor with that kind and line; this holds for
    a step as written in the file as well as one load_steps returned. None for a step that is not an ask."""
    if step.get("kind") != "ask":
        return None
    declared = step.get("advisor")
    if not isinstance(declared, dict):
        return dict(DEFAULT_ADVISOR)
    if "agent" in declared:
        return declared
    return {**DEFAULT_ADVISOR, **{key: declared[key] for key in ("kind", "says") if key in declared}}


def _check_advisor(entry, step, plugin_root, agents_dir):
    """The ask step's advisor as a branch {name: "advisor", agent, procedure, tools, inputs, kind, says}. An entry
    naming an agent has its agent and procedure pass the checks a worker's do; one naming none (only `kind` and
    `says`) takes the shared stop advisor's agent, procedure, tools and inputs. `kind` is one of STOP_KINDS
    (DEFAULT_STOP_KIND when absent); `says` is one line or None."""
    if not isinstance(entry, dict):
        raise StepFileError("bad-type", step, "advisor", "advisor must be an object of agent, procedure and tools")
    for key in entry:
        if key not in _ADVISOR_KEYS:
            raise StepFileError("unknown-key", step, "advisor", f"unknown advisor key {key!r}")
    kind = entry.get("kind", DEFAULT_STOP_KIND)
    if kind not in STOP_KINDS:
        raise StepFileError(
            "unknown-advisor-kind", step, "advisor.kind", f"kind {kind!r} is not one of {', '.join(STOP_KINDS)}"
        )
    says = entry.get("says")
    if "says" in entry:
        _need_str(says, step, "advisor.says")
        if "\n" in says or "\r" in says:
            raise StepFileError("bad-type", step, "advisor.says", "says must be one line")
    if not any(key in entry for key in ("agent", "procedure", "tools", "inputs")):
        return {**DEFAULT_ADVISOR, "kind": kind, "says": says}
    if "agent" not in entry:
        raise StepFileError("missing-field", step, "advisor", "an advisor needs 'agent'")
    _need_str(entry["agent"], step, "advisor.agent")
    procedure = _check_procedure(entry.get("procedure"), step, plugin_root)
    tools = _check_worker_agent(entry["agent"], entry, step, "advisor.agent", agents_dir)
    inputs = _check_inputs(entry, step, "advisor.inputs", entry["agent"], agents_dir)
    return {
        "name": ADVISOR_BRANCH,
        "agent": entry["agent"],
        "procedure": procedure,
        "tools": tools,
        "inputs": inputs,
        "kind": kind,
        "says": says,
    }


def _check_step(raw, index, harness, agents_dir):
    if not isinstance(raw, dict):
        raise StepFileError("bad-type", None, f"steps[{index}]", f"step {index} must be an object")
    name = raw.get("name")
    label = name if isinstance(name, str) and name else f"steps[{index}]"
    for key in raw:
        if key in _CONDITION_KEYS:
            raise StepFileError(
                "condition-key", label, key, f"{key!r} is a condition; a step file branches only on outcomes"
            )
        if key not in _ALL_FIELDS:
            raise StepFileError("unknown-key", label, key, f"unknown key {key!r}")
    for key, value in raw.items():
        _scan(value, label, key, harness)
    _need_str(name, label, "name")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise StepFileError("unknown-kind", name, "kind", f"kind {kind!r} is not one of {', '.join(KINDS)}")
    if "on_failure" in raw and kind != "worker":
        raise StepFileError(
            "on-failure-not-worker", name, "on_failure", f"a {kind} step takes no 'on_failure'; only a worker does"
        )
    if "on_failure" in raw and "branches" in raw:
        raise StepFileError(
            "on-failure-on-group", name, "on_failure", "a group step takes no 'on_failure'; its branches park alone"
        )
    for key in raw:
        if key not in ("name", "kind") and key not in _KIND_FIELDS[kind]:
            raise StepFileError("field-not-for-kind", name, key, f"a {kind} step takes no {key!r}")
    for key in _REQUIRED[kind]:
        if key not in raw:
            raise StepFileError("missing-field", name, key, f"a {kind} step needs {key!r}")
    if kind == "worker":
        if "branches" in raw:
            for key in ("agent", "procedure", "tools", "inputs"):
                if key in raw:
                    raise StepFileError(
                        "branches-with-step-worker-field",
                        name,
                        key,
                        f"a step with branches takes its {key!r} from each branch, not the step",
                    )
        elif "agent" not in raw:
            raise StepFileError("missing-field", name, "agent", "a worker step needs 'agent' or 'branches'")
    step = {
        "name": name,
        "kind": kind,
        "agent": None,
        "procedure": None,
        "script": None,
        "render": None,
        "form": None,
        "tools": None,
        "inputs": None,
        "branches": None,
        "outcomes": {},
        "success": [],
        "requires": {},
        "files": {},
        "file_keys": {},
        "file_checks": {},
        "item_limit": None,
        "on_failure": None,
        "advisor": None,
    }
    if "on_failure" in raw:
        _need_str(raw["on_failure"], name, "on_failure")
        step["on_failure"] = raw["on_failure"]
    for key in ("agent", "script", "render"):
        if key in raw:
            _need_str(raw[key], name, key)
            step[key] = raw[key]
    if "outcomes" in raw:
        outs = raw["outcomes"]
        if not isinstance(outs, dict) or not outs or not all(isinstance(v, str) and v for v in outs.values()):
            raise StepFileError("bad-type", name, "outcomes", "outcomes must map each outcome name to a step name")
        step["outcomes"] = dict(outs)
    if kind == "ask" and "form" in raw:
        if raw["form"] != "questions":
            raise StepFileError("unknown-form", name, "form", "form must be 'questions'")
        if step["render"] is None:
            raise StepFileError("form-needs-render", name, "form", "a questions form needs a render script")
        step["form"] = raw["form"]
    if kind == "ask" and "advisor" in raw:
        step["advisor"] = _check_advisor(raw["advisor"], name, Path(agents_dir).parent, agents_dir)
    if kind == "script":
        outs = step["outcomes"]
        if "item" in outs and "none" not in outs:
            raise StepFileError("loop-missing-none", name, "outcomes", "a loop needs a 'none' outcome past the loop")
        if "none" in outs and "item" not in outs:
            raise StepFileError(
                "loop-missing-item", name, "outcomes", "a loop needs an 'item' outcome into the loop body"
            )
        if "item_limit" in raw:
            limit = raw["item_limit"]
            if "item" not in outs:
                raise StepFileError("item-limit-not-loop", name, "item_limit", "only a loop step takes an item_limit")
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise StepFileError("bad-type", name, "item_limit", "item_limit must be an integer")
            if not 1 <= limit <= 100:
                raise StepFileError(
                    "item-limit-out-of-range", name, "item_limit", f"item_limit {limit} is not from 1 to 100"
                )
            step["item_limit"] = limit
    if kind == "worker":
        succ = raw["success"]
        if not isinstance(succ, list) or not succ or not all(isinstance(s, str) for s in succ):
            raise StepFileError("bad-type", name, "success", "success must list outcome names")
        for s in succ:
            if s not in step["outcomes"]:
                raise StepFileError("unknown-outcome", name, "success", f"success outcome {s!r} is not an outcome")
        step["success"] = list(succ)
        req = raw.get("requires", {})
        if not isinstance(req, dict) or not all(
            isinstance(v, list) and all(isinstance(c, str) for c in v) for v in req.values()
        ):
            raise StepFileError("bad-type", name, "requires", "requires must map a success outcome to a list of claims")
        for outcome, claims in req.items():
            if outcome not in step["success"]:
                raise StepFileError("unknown-outcome", name, "requires", f"{outcome!r} is not a success outcome")
            for c in claims:
                if not _CLAIM.match(c):
                    raise StepFileError("bad-type", name, "requires", f"claim {c!r} is not a plain claim name")
        step["requires"] = {k: list(v) for k, v in req.items()}
        wanted = raw.get("files", {})
        if not isinstance(wanted, dict) or not all(
            isinstance(v, list) and v and all(isinstance(n, str) and _FILE_NAME.match(n) for n in v)
            for v in wanted.values()
        ):
            raise StepFileError("bad-type", name, "files", "files must map a success outcome to a list of file names")
        for outcome in wanted:
            if outcome not in step["success"]:
                raise StepFileError("unknown-outcome", name, "files", f"{outcome!r} is not a success outcome")
        step["files"] = {k: list(v) for k, v in wanted.items()}
        keyed = raw.get("file_keys", {})
        if not isinstance(keyed, dict) or not all(
            isinstance(v, list) and v and all(isinstance(k, str) and _TOOL_NAME.match(k) for k in v)
            for v in keyed.values()
        ):
            raise StepFileError("bad-type", name, "file_keys", "file_keys must map a file name to a list of keys")
        named = {n for names in step["files"].values() for n in names}
        for fname in keyed:
            if fname not in named or not fname.endswith(".json"):
                raise StepFileError("unknown-file", name, "file_keys", f"{fname!r} is not a .json file in files")
        step["file_keys"] = {k: list(v) for k, v in keyed.items()}
        checks = raw.get("file_checks", {})
        if not isinstance(checks, dict) or not all(
            isinstance(v, str) and _CHECK_MODULE.fullmatch(v) for v in checks.values()
        ):
            raise StepFileError(
                "bad-type", name, "file_checks", "file_checks must map a file name to a script module name"
            )
        for fname, module in checks.items():
            if fname not in named or not fname.endswith(".json"):
                raise StepFileError("unknown-file", name, "file_checks", f"{fname!r} is not a .json file in files")
            if not _defines_check_file(SCRIPTS_DIR / f"{module}.py"):
                raise StepFileError(
                    "unknown-check", name, "file_checks", f"{module!r} is not a script that defines check_file"
                )
        step["file_checks"] = dict(checks)
        plugin_root = Path(agents_dir).parent
        if "branches" in raw:
            step["branches"] = _check_branches(raw["branches"], name, plugin_root, agents_dir)
        else:
            step["procedure"] = _check_procedure(raw.get("procedure"), name, plugin_root)
            step["tools"] = _check_worker_agent(step["agent"], raw, name, "agent", agents_dir)
            step["inputs"] = _check_inputs(raw, name, "inputs", step["agent"], agents_dir)
    return step


def validate_steps(doc, *, agents_dir, harness_names) -> dict:
    harness = _harness_pattern(harness_names)
    if not isinstance(doc, dict):
        raise StepFileError("bad-type", None, None, "the file must hold a JSON object")
    for key in doc:
        if key not in _TOP_KEYS:
            if key in _CONDITION_KEYS:
                raise StepFileError("condition-key", None, key, f"{key!r} is a condition")
            raise StepFileError("unknown-key", None, key, f"unknown key {key!r}")
    ritual = doc.get("ritual")
    if "ritual" in doc:
        _scan(ritual, None, "ritual", harness)
        _need_str(ritual, None, "ritual")
    raw_steps = doc.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise StepFileError("no-steps", None, "steps", "the file needs a non-empty steps list")
    steps: dict[str, dict] = {}
    for i, raw in enumerate(raw_steps):
        step = _check_step(raw, i, harness, agents_dir)
        if step["name"] in steps:
            raise StepFileError("duplicate-step", step["name"], "name", f"step {step['name']!r} appears twice")
        steps[step["name"]] = step
    for step in steps.values():
        for outcome, target in step["outcomes"].items():
            if target not in steps:
                raise StepFileError(
                    "unknown-step",
                    step["name"],
                    f"outcomes.{outcome}",
                    f"outcome {outcome!r} leads to {target!r}, which is not a step",
                )
    for step in steps.values():
        if step["on_failure"] is not None and step["on_failure"] not in steps:
            raise StepFileError(
                "on-failure-unknown-step",
                step["name"],
                "on_failure",
                f"on_failure names {step['on_failure']!r}, which is not a step",
            )
    for step in steps.values():
        if step["on_failure"] == step["name"]:
            raise StepFileError(
                "on-failure-self", step["name"], "on_failure", "on_failure names the step itself, which would loop"
            )
    start = next(iter(steps))
    seen, stack = {start}, [start]
    while stack:
        current = steps[stack.pop()]
        for target in [*current["outcomes"].values(), *([current["on_failure"]] if current["on_failure"] else [])]:
            if target not in seen:
                seen.add(target)
                stack.append(target)
    for name in steps:
        if name not in seen:
            raise StepFileError("unreachable-step", name, "name", f"step {name!r} cannot be reached from {start!r}")
    return {"ritual": ritual, "start": start, "steps": steps}


def load_steps(path, *, agents_dir=DEFAULT_AGENTS_DIR, harness_names) -> dict:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise StepFileError("unreadable-file", None, None, f"cannot read {path}: {exc}") from None
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise StepFileError("not-json", None, None, f"{path} is not JSON: {exc}") from None
    return validate_steps(doc, agents_dir=agents_dir, harness_names=harness_names)


def read_harness_names() -> list[str]:
    """The registry's harness names and aliases, from `trailhead worker harnesses --json`."""
    try:
        r = subprocess.run(["trailhead", "worker", "harnesses", "--json"], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise HarnessNamesUnavailable(f"trailhead worker harnesses exited {r.returncode}")
        answer = json.loads(r.stdout)
        return [*answer["harnesses"], *answer["aliases"]]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as exc:
        raise HarnessNamesUnavailable(f"trailhead worker harnesses could not be read: {exc}") from None


def main(
    argv=None, *, agents_dir=DEFAULT_AGENTS_DIR, harness_reader=read_harness_names, stdout=None, stderr=None
) -> int:
    out, err = stdout or sys.stdout, stderr or sys.stderr
    parser = argparse.ArgumentParser(prog=PROG, exit_on_error=False)
    parser.add_argument("file")
    try:
        args = parser.parse_args(argv)
    except (argparse.ArgumentError, SystemExit):
        print(f"{PROG}: reason-code: usage (step -, field -)\nusage: {PROG} FILE", file=err)
        return 2
    try:
        names = harness_reader()
    except HarnessNamesUnavailable as exc:
        print(f"{PROG}: reason-code: harness-names-unreadable (step -, field -)\n{exc}", file=err)
        return 2
    try:
        loaded = load_steps(args.file, agents_dir=agents_dir, harness_names=names)
    except StepFileError as exc:
        print(
            f"{PROG}: reason-code: {exc.code} (step {exc.step or '-'}, field {exc.field or '-'})\n{exc.message}",
            file=err,
        )
        return 1
    print(json.dumps(loaded), file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
