"""Strict loader for a corpus's ``evals/eval-gate.json``.

Shape::

    {"schema_version": 1,
     "runner": {"model": str, "allow_tools": [str, ...], "max_cost_usd": number,
                "push_model": str (optional), "build_session_runs": int (optional)},
     "cases": {"<case>": {"measures": ["<plugin-relative path>", ...],
                          "entry": "<plugin-relative .md path>" (optional),
                          "branches": ["<plugin-relative .md path>", ...] (optional, needs entry),
                          "runs": int (optional, default 3),
                          "pass_at": int (optional),
                          "merge_only": bool (optional, default false),
                          "needs_merge_model": str (optional),
                          "paused": bool (optional)}},
     "paused": bool (optional, default false)}

A case names what a change can affect by ``measures`` (every file it reads), by a declaration, or both. The
declaration is ``entry``, the skill or agent the case starts from, plus ``branches``, the procedure files it may
descend into; a pure declaration has an empty ``measures``. A case with neither ``measures`` nor ``entry`` is a
fault, as is ``branches`` without ``entry``. ``entry`` and every branch are plugin-relative skill or agent
files (``skills/<...>.md`` or ``agents/<name>.md``) with no ``..`` segment, present under the plugin root when it
is given. A mapping that declares ``entry`` is read only by a
gate that understands it, so land the gate before any mapping that uses the key.
``pass_at`` defaults to 2 when ``runs`` is 3; any other ``runs`` must declare its
own ``pass_at``, which must lie in ``1..runs``. ``case.yaml`` is checked for
presence only. ``runs`` lies in 1..10; ``runner.model`` is a conservative model id, each
``runner.allow_tools`` entry a tool name (letters, digits, ``_``) with at most one
single-line parenthesised argument of printable ASCII (0x20-0x7E) holding no parenthesis and no square bracket
(a grant argument cannot contain either, by design: the runner splits the list on commas and spaces outside
brackets and tracks them with a flag, not a depth, so a bracket inside an argument could carry a second grant in one
entry; control characters, line terminators and all other non-ASCII are refused too), and
``runner.max_cost_usd`` a finite number in (0, 25].
``paused`` is a boolean; true means the operator has paused every eval of the corpus (``portage eval start``
refuses its cases and the gate does not run them), false or absent means not paused. Any other value is a fault.
A case may carry its own ``paused`` boolean, which wins over the corpus's for that case alone: ``false`` lets one case
run in a paused corpus, ``true`` pauses one case in a running corpus, and an absent key inherits the corpus's value.
``Mapping.case_paused`` is the one place that combines the two; any other value is a fault.
``merge_only`` marks a case the push tier leaves out; it must be a boolean.
``runner.push_model`` is the model the push tier runs every case on (same shape as ``runner.model``,
which the merge tier uses); it is carried in the runner dict only when configured.
``runner.build_session_runs`` is how many times ``portage eval start`` runs a build session on the push model, an
integer in 1..10 (a boolean is not one); it needs ``push_model`` and is carried in the runner dict only when set. The
eval gate never reads it: the plan's runner block and the pass-cache key are the same with or without it.
``needs_merge_model`` marks a case the push tier cannot trust to the cheaper model and states why: a
reason of 1-200 characters, one line, starting with a letter or digit and otherwise letters, digits,
space and ``.,;'()_-``, and never containing ``www.`` in any case. A GitHub autolink needs a scheme (``:``),
a path (``/``), an address (``@``) or a ``www.`` prefix, and the charset or the ``www.`` rule excludes each, so a reason
can never form such a link in a PR body. It does not stop GitHub's same-repo references: text such as ``GH-123`` or a
commit SHA still links.
A fault names a case by its key and echoes any other mapping value only when ``echo`` finds it safe (it matches
``ECHO_SAFE``); otherwise it names the value by its position (``#2``), so mapping text never reaches a report.
``MAX_MAPPING_FILES``, ``MAX_CASES_PER_MAPPING``, ``MAX_PROCEDURE_FILES`` and ``MAX_BLOB_BYTES`` (the most bytes
one procedure file may hold) are the bounds later stages enforce. A case's ``measures`` and ``branches`` each hold at
most ``MAX_CASE_LIST`` paths and no path twice.
Every fault raises ``MappingError`` carrying the mapping file and a one-line fault, never a traceback.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MAPPING_NAME = "eval-gate.json"
SCHEMA_VERSION = 1
DEFAULT_RUNS = 3
DEFAULT_PASS_AT = 2
CASE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*\Z")
CORPUS_PATH = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/-]{0,199}\Z")
TOOL_GRANT = re.compile(r"^[A-Za-z0-9_]+(?:\([\x20\x21\x23-\x26\x2a-\x5a\x5e\x5f\x61-\x7e]*\))?\Z")
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
NEEDS_MERGE_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .,;'()_-]{0,199}\Z")
_AUTOLINK = "www."
MAX_COST_USD = 25
MAX_RUNS = 10
MAX_MAPPING_FILES = 32
MAX_CASES_PER_MAPPING = 256
MAX_PROCEDURE_FILES = 2000
MAX_BLOB_BYTES = 1 << 20
MAX_CASE_LIST = 64
ECHO_SAFE = re.compile(r"^[A-Za-z0-9._/-]{1,120}\Z")

_TOP_KEYS = {"schema_version", "runner", "cases", "paused"}
_RUNNER_REQUIRED = {"model", "allow_tools", "max_cost_usd"}
_RUNNER_KEYS = _RUNNER_REQUIRED | {"push_model", "build_session_runs"}
MAX_BUILD_SESSION_RUNS = 10
_CASE_KEYS = {"measures", "entry", "branches", "runs", "pass_at", "merge_only", "needs_merge_model", "paused"}


class MappingError(Exception):
    def __init__(self, file: str, fault: str):
        super().__init__(f"{file}: {fault}")
        self.file = file
        self.fault = fault
        self.revision = "head"


@dataclass(frozen=True)
class Case:
    name: str
    measures: tuple[str, ...]
    runs: int
    pass_at: int
    merge_only: bool = False
    needs_merge_model: str | None = None
    entry: str | None = None
    branches: tuple[str, ...] = ()
    paused: bool | None = None


@dataclass(frozen=True)
class Mapping:
    runner: dict
    cases: dict[str, Case]
    paused: bool = False

    def case_paused(self, name: str) -> bool:
        """Whether the operator has paused ``name``: its own ``paused`` when it sets one, else the corpus's."""
        case = self.cases.get(name)
        return self.paused if case is None or case.paused is None else case.paused


def valid_corpus_path(root: object) -> bool:
    """A repo-relative corpus (plugin root) path safe to print: the empty root, or
    a conservative-character path with no ``..`` segment."""
    if root == "":
        return True
    return isinstance(root, str) and bool(CORPUS_PATH.match(root)) and ".." not in PurePosixPath(root).parts


MAX_DERIVED_SHOWN = 20


def derived_names(files) -> str:
    """The derived files for a report line: the first ``MAX_DERIVED_SHOWN`` through ``echo``, then
    ``... (+K more)`` for the rest."""
    shown = ", ".join(echo(f, i) for i, f in enumerate(files[:MAX_DERIVED_SHOWN], 1))
    extra = len(files) - MAX_DERIVED_SHOWN
    return f"{shown}, ... (+{extra} more)" if extra > 0 else shown


def echo(value: object, position: int) -> str:
    """``value`` itself when it is safe to print, otherwise ``#<position>``."""
    if isinstance(value, str) and ECHO_SAFE.match(value):
        return value
    return f"#{position}"


def _q(value: object, position: int) -> str:
    shown = echo(value, position)
    return shown if shown.startswith("#") else f"'{shown}'"


def _grant_rejection(grant: str) -> str:
    name, opened, rest = grant.partition("(")
    if not name or not re.fullmatch(r"[A-Za-z0-9_]+", name):
        return "; the tool name is empty or holds a character other than letters, digits and underscore"
    if not opened:
        return ""
    if ")" not in rest:
        return "; the grant has no closing parenthesis"
    if not rest.endswith(")"):
        return "; text follows the closing parenthesis"
    argument = rest[:-1]
    for char, what in (("\x00", "a NUL"), ("\n", "a line break"), ("\r", "a line break")):
        if char in argument:
            return f"; the argument holds {what}, which is not allowed"
    if "(" in argument or ")" in argument:
        return "; the argument holds a bracket, which is not allowed"
    if "[" in argument or "]" in argument:
        return "; the argument holds a square bracket, which is not allowed"
    if any(char in argument for char in "\"'`\\"):
        return "; the argument holds a quote or backslash, which is not allowed"
    if "\u2028" in argument or "\u2029" in argument:
        return "; the argument holds a line terminator, which is not allowed"
    for char in argument:
        if ord(char) < 0x20 or 0x7f <= ord(char) <= 0x9f:
            return "; the argument holds a control character, which is not allowed"
    if not argument.isascii():
        return "; the argument holds a non-ASCII character, which is not allowed"
    return ""


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _keys(obj: dict, allowed: set[str], where: str, file: str) -> None:
    for position, key in enumerate(obj, 1):
        if key not in allowed:
            raise MappingError(file, f"unknown key {_q(key, position)} in {where}")


def _model_id(obj: dict, key: str, file: str) -> str:
    if not isinstance(obj[key], str) or not MODEL_ID.match(obj[key]):
        raise MappingError(file, f"runner.{key} must match {MODEL_ID.pattern}")
    return obj[key]


def _runner(obj, file: str) -> dict:
    if not isinstance(obj, dict):
        raise MappingError(file, "runner must be an object")
    _keys(obj, _RUNNER_KEYS, "runner", file)
    missing = sorted(_RUNNER_REQUIRED - set(obj))
    if missing:
        raise MappingError(file, f"runner is missing {missing[0]!r}")
    _model_id(obj, "model", file)
    tools = obj["allow_tools"]
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        raise MappingError(file, "runner.allow_tools must be a list of strings")
    for position, t in enumerate(tools, 1):
        if not TOOL_GRANT.match(t):
            raise MappingError(file, f"runner.allow_tools entry {_q(t, position)} must be a tool name, "
                                     "optionally followed by one parenthesised argument of printable ASCII "
                                     "(space to tilde) on one line, with no parentheses, square brackets, "
                                     "quotes or backslashes inside"
                                     f"{_grant_rejection(t)}")
    cost = obj["max_cost_usd"]
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not 0 < cost <= MAX_COST_USD:
        raise MappingError(file, f"runner.max_cost_usd must be a finite number in (0, {MAX_COST_USD}]")
    runner = {"model": obj["model"], "allow_tools": list(tools), "max_cost_usd": cost}
    if "push_model" in obj:
        runner["push_model"] = _model_id(obj, "push_model", file)
    if "build_session_runs" in obj:
        count = obj["build_session_runs"]
        if not _is_int(count) or not 1 <= count <= MAX_BUILD_SESSION_RUNS:
            raise MappingError(file, f"runner.build_session_runs must be an integer in 1..{MAX_BUILD_SESSION_RUNS}")
        if "push_model" not in obj:
            raise MappingError(file, "runner.build_session_runs requires runner.push_model")
        runner["build_session_runs"] = count
    return runner


def is_procedure_path(rel: str) -> bool:
    """A skill file (``skills/<...>.md``, below the skill directory) or an agent file (``agents/<name>.md``)."""
    parts = PurePosixPath(rel).parts
    return rel.endswith(".md") and bool(parts) and ((parts[0] == "skills" and len(parts) > 1)
                                                     or (parts[0] == "agents" and len(parts) == 2))


def _path(path, what: str, case: str, position: int, file: str, plugin_root: Path | None,
          *, markdown: bool = False) -> str:
    if not isinstance(path, str) or not path:
        raise MappingError(file, f"case {case}: {what} entries must be non-empty strings")
    shown = _q(path, position)
    if path.startswith("/") or "\\" in path or "\0" in path or re.match(r"^[A-Za-z]:", path):
        raise MappingError(file, f"case {case}: {what} path {shown} must be relative (absolute or unsafe path)")
    if ".." in PurePosixPath(path).parts:
        raise MappingError(file, f"case {case}: {what} path {shown} must not contain '..'")
    if markdown and not path.endswith(".md"):
        raise MappingError(file, f"case {case}: {what} path {shown} must end in .md")
    if markdown and not is_procedure_path(PurePosixPath(path).as_posix()):
        raise MappingError(file, f"case {case}: {what} path {shown} must be a skill or agent file "
                                 "(skills/.../x.md or agents/x.md)")
    if plugin_root is not None:
        target = (plugin_root / path).resolve()
        if not target.is_relative_to(plugin_root.resolve()) or not target.exists():
            raise MappingError(file, f"case {case}: {what} path {shown} does not exist under the plugin root")
    return PurePosixPath(path).as_posix()


def _bounded_list(items: list, what: str, ref: str, file: str) -> None:
    if len(items) > MAX_CASE_LIST:
        raise MappingError(file, f"case {ref}: {what} holds {len(items)} paths, over the cap of {MAX_CASE_LIST}")


def _distinct(paths: tuple[str, ...], raw: list, what: str, ref: str, file: str) -> tuple[str, ...]:
    seen: set[str] = set()
    for i, path in enumerate(paths, 1):
        if path in seen:
            raise MappingError(file, f"case {ref}: {what} path {_q(raw[i - 1], i)} repeats an earlier entry")
        seen.add(path)
    return paths


def _case(position: int, name: str, obj, file: str, plugin_root: Path | None, evals_dir: Path | None) -> Case:
    ref = _q(name, position)
    if not CASE_NAME.match(name):
        raise MappingError(file, f"case name {ref} must match {CASE_NAME.pattern}")
    if not isinstance(obj, dict):
        raise MappingError(file, f"case {ref} must be an object")
    _keys(obj, _CASE_KEYS, f"case {ref}", file)
    entry = obj.get("entry")
    if "entry" in obj:
        if not isinstance(entry, str):
            raise MappingError(file, f"case {ref}: entry must be a string")
        entry = _path(entry, "entry", ref, 1, file, plugin_root, markdown=True)
    branches = obj.get("branches", [])
    if "branches" in obj and entry is None:
        raise MappingError(file, f"case {ref}: branches requires entry")
    if not isinstance(branches, list) or not all(isinstance(b, str) for b in branches):
        raise MappingError(file, f"case {ref}: branches must be a list of strings")
    _bounded_list(branches, "branches", ref, file)
    branch_paths = _distinct(tuple(_path(b, "branches", ref, i, file, plugin_root, markdown=True)
                                   for i, b in enumerate(branches, 1)), branches, "branches", ref, file)
    measures = obj.get("measures", [])
    if not isinstance(measures, list):
        raise MappingError(file, f"case {ref}: measures must be a list")
    if not measures and entry is None:
        raise MappingError(file, f"case {ref} needs measures or entry")
    _bounded_list(measures, "measures", ref, file)
    paths = _distinct(tuple(_path(m, "measures", ref, i, file, plugin_root) for i, m in enumerate(measures, 1)),
                      measures, "measures", ref, file)
    runs = obj.get("runs", DEFAULT_RUNS)
    if not _is_int(runs) or not 1 <= runs <= MAX_RUNS:
        raise MappingError(file, f"case {ref}: runs must be an integer in 1..{MAX_RUNS}")
    if "pass_at" in obj:
        pass_at = obj["pass_at"]
        if not _is_int(pass_at) or not 1 <= pass_at <= runs:
            raise MappingError(file, f"case {ref}: pass_at must be an integer in 1..{runs}")
    elif runs == DEFAULT_RUNS:
        pass_at = DEFAULT_PASS_AT
    else:
        raise MappingError(file, f"case {ref}: runs={runs} requires its own pass_at")
    if evals_dir is not None and not (evals_dir / name / "case.yaml").is_file():
        raise MappingError(file, f"case {ref} has no case.yaml")
    merge_only = obj.get("merge_only", False)
    if not isinstance(merge_only, bool):
        raise MappingError(file, f"case {ref}: merge_only must be a boolean")
    needs_merge_model = obj.get("needs_merge_model")
    if "needs_merge_model" in obj and not (
        isinstance(needs_merge_model, str) and NEEDS_MERGE_MODEL.match(needs_merge_model)
        and _AUTOLINK not in needs_merge_model.lower()
    ):
        raise MappingError(file, f"case {ref}: needs_merge_model must be a reason of 1-200 characters on one line, "
                                 "starting with a letter or digit, using only letters, digits, space and .,;'()_- "
                                 "and not containing 'www.'")
    paused = obj.get("paused")
    if "paused" in obj and not isinstance(paused, bool):
        raise MappingError(file, f"case {ref}: paused must be a boolean")
    return Case(name, paths, runs, pass_at, merge_only, needs_merge_model, entry, branch_paths, paused)


def load_mapping(
    text: str, file: str, *, plugin_root: Path | None = None, evals_dir: Path | None = None
) -> Mapping:
    """Parse and validate ``text``. With ``plugin_root``/``evals_dir`` the measured
    paths and ``case.yaml`` files are also checked on disk."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise MappingError(file, f"not valid JSON ({e})") from None
    if not isinstance(data, dict):
        raise MappingError(file, "top level must be an object")
    _keys(data, _TOP_KEYS, "the mapping", file)
    if data.get("schema_version") != SCHEMA_VERSION or isinstance(data.get("schema_version"), bool):
        raise MappingError(file, f"schema_version must be {SCHEMA_VERSION}")
    if "runner" not in data or "cases" not in data:
        raise MappingError(file, "runner and cases are both required")
    runner = _runner(data["runner"], file)
    if not isinstance(data["cases"], dict):
        raise MappingError(file, "cases must be an object")
    if len(data["cases"]) > MAX_CASES_PER_MAPPING:
        raise MappingError(file, f"{len(data['cases'])} cases in {_q(file, 1)} exceed the cap of "
                                 f"{MAX_CASES_PER_MAPPING}")
    cases = {n: _case(i, n, o, file, plugin_root, evals_dir)
             for i, (n, o) in enumerate(data["cases"].items(), 1)}
    paused = data.get("paused", False)
    if not isinstance(paused, bool):
        raise MappingError(file, "paused must be a boolean")
    return Mapping(runner, cases, paused)


def resolve_runner(runner: dict, tier: str, needs_merge_model: str | None) -> dict:
    """The runner block a case runs under at ``tier``: ``runner`` is the base mapping's block and
    ``needs_merge_model`` the base's mark for the case. The merge tier runs ``model``; the push tier
    runs ``push_model`` unless the case is marked or the block has none, then ``model``. The result
    never carries ``push_model``."""
    model = runner["model"]
    if tier == "push" and needs_merge_model is None:
        model = runner.get("push_model") or model
    return {"model": model, "allow_tools": runner["allow_tools"], "max_cost_usd": runner["max_cost_usd"]}


def unmapped_runner_cases(corpus: Path) -> list[str]:
    """Case directories under ``corpus`` (an ``evals`` dir) holding a ``case.yaml``
    with no entry in its ``eval-gate.json``. Raises ``MappingError`` on a bad mapping."""
    corpus = Path(corpus)
    mapping_file = corpus / MAPPING_NAME
    mapped: set[str] = set()
    if mapping_file.is_file():
        mapped = set(load_mapping(mapping_file.read_text(), str(mapping_file)).cases)
    return sorted(
        d.name for d in corpus.iterdir()
        if d.is_dir() and (d / "case.yaml").is_file() and d.name not in mapped
    )
