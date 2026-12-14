#!/usr/bin/env python3
"""Find eval cases to retire, and retire them.

Each plugin's eval corpus is `tools/<tool>/plugins/<tool>/evals/`: one directory per case and an
`eval-gate.json` whose `cases` object maps each case name to the plugin-relative files it measures
(`measures`, plus `entry` and `branches` when the case declares them). A case counts as core unless its
entry says `"merge_only": true`. A directory whose name starts with `_` holds shared helpers, not a case.

Usage:
    eval_retire.py list --root <repo root>
    eval_retire.py retire --root <repo root> --plugin <tool> --case <name> [--case <name> ...]
                          --reason <text> [--reason <text> ...]

`list` is read-only. For every corpus that has an `eval-gate.json` it prints JSON lines, plugins in name
order:

- `{"kind": "candidate", "plugin", "case", "why", "gone", "skills"}`, one per case that is a retirement
  candidate on mechanical grounds, by case name. `gone` lists the case's listed paths that no longer exist
  under the plugin root; `skills` lists the gone skill directories (below) the case measures or is named
  for. `why` is one code, the first that applies:
    - `measured-prose-gone`: every path the case lists is gone;
    - `partly-gone`: some are;
    - `retired-skill`: none is, but the case is named for a gone skill directory (its name is the
      skill's name or starts with `<skill>-`).
  A gone skill directory is derived from the mapping alone: a `skills/<name>/...` path listed by any case
  of the corpus whose `skills/<name>/` directory no longer exists.
- `{"kind": "measured", "plugin", "file", "count", "core", "cases"}`, one per listed file, by path: how
  many cases list it, how many of those are core, and their names.

A case directory with no mapping entry is not reported: the corpus tests already refuse one.

`retire` deletes each named case directory and removes its mapping entry. `--reason` is given once
(shared by every case) or once per `--case`, in order. It checks everything before it writes anything,
and refuses with nothing written when:

- a plugin or case name does not match `^[a-z0-9][a-z0-9._-]*$` (`unsafe-name`), or a case directory
  is a symlink (`unsafe-name`);
- the plugin has no `evals/eval-gate.json` (`no-corpus`);
- a case has neither a directory nor a mapping entry (`case-missing`);
- a case is named twice (`duplicate-case`), the reason count is neither 1 nor the case count
  (`reason-count`), or a reason is blank or holds a line break or control character (`bad-reason`);
- removing the cases would leave a listed file that still exists under the plugin root with no core
  case, where it had one before (`last-core-case`, naming the file). A file that is gone carries no
  such floor, so the last case of a gone file can be retired.

The mapping is written back atomically (a temporary file in the same directory, then a rename) with
the indentation of its first indented line, `ensure_ascii` on unless the file already holds a non-ASCII
character, and a trailing newline when it had one; key order is kept. Then the case directories are
deleted. It prints `retired: <plugin>/<case> | <reason>` per case, in the order named.

Both commands refuse a malformed mapping (`mapping-malformed`): text that is not JSON, a top level or
`cases` that is not an object, an entry that is not an object, a case name of the wrong shape, a
`measures` or `branches` that is not a list of non-empty strings, an `entry` that is not one, or a
path that is absolute or holds a `..` segment or a backslash. A refusal prints `reason: <detail>` and
`reason-code: <code>` on stderr and exits 2; nothing goes to stdout. Success exits 0.

Retiring is reversible from version control; the commit that retires a case carries its reason.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path, PurePosixPath

NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*\Z")
MAPPING = "eval-gate.json"
_LINE_BREAKS = {"\x7f", chr(0x2028), chr(0x2029)}


class Refusal(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _safe_path(path: object) -> bool:
    if not isinstance(path, str) or not path:
        return False
    if path.startswith("/") or "\\" in path or "\0" in path:
        return False
    return ".." not in PurePosixPath(path).parts


def _listed(entry: dict) -> list[str]:
    """Every path the entry lists, in order, each once."""
    paths = list(entry.get("measures", []))
    if "entry" in entry:
        paths.append(entry["entry"])
    paths.extend(entry.get("branches", []))
    return list(dict.fromkeys(paths))


def _skill(path: str) -> str | None:
    """The skill directory a `skills/<name>/...` path sits in."""
    parts = PurePosixPath(path).parts
    return parts[1] if len(parts) > 2 and parts[0] == "skills" else None


def load_mapping(mapping_file: Path) -> tuple[dict, str]:
    """The parsed mapping and its text; `Refusal` when it is malformed."""
    where = str(mapping_file)
    text = mapping_file.read_text(encoding="utf-8")
    try:
        doc = json.loads(text)
    except ValueError:
        raise Refusal("mapping-malformed", f"{where}: not JSON") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("cases", {}), dict):
        raise Refusal("mapping-malformed", f"{where}: the top level and 'cases' must be objects")
    for name, entry in doc.get("cases", {}).items():
        if not NAME.match(name):
            raise Refusal("mapping-malformed", f"{where}: a case name does not match {NAME.pattern}")
        if not isinstance(entry, dict):
            raise Refusal("mapping-malformed", f"{where}: case {name} must be an object")
        for key in ("measures", "branches"):
            value = entry.get(key, [])
            if not isinstance(value, list) or not all(_safe_path(p) for p in value):
                raise Refusal("mapping-malformed",
                              f"{where}: case {name}: {key} must be a list of safe relative paths")
        if "entry" in entry and not _safe_path(entry["entry"]):
            raise Refusal("mapping-malformed", f"{where}: case {name}: entry must be a safe relative path")
    return doc, text


def _corpora(root: Path) -> list[tuple[str, Path]]:
    """(plugin, plugin root) for every plugin with an eval mapping, by plugin name."""
    return sorted((f.parent.parent.name, f.parent.parent)
                  for f in root.glob(f"tools/*/plugins/*/evals/{MAPPING}"))


def report(plugin: str, plugin_root: Path, cases: dict) -> list[dict]:
    """The candidate lines, then the measured-file lines, of one corpus."""
    gone_skills = {s for entry in cases.values() for p in _listed(entry)
                   if (s := _skill(p)) and not (plugin_root / "skills" / s).is_dir()}
    lines = []
    for name in sorted(cases):
        listed = _listed(cases[name])
        gone = [p for p in listed if not (plugin_root / p).exists()]
        named_for = {s for s in gone_skills if name == s or name.startswith(f"{s}-")}
        skills = sorted({_skill(p) for p in listed} & gone_skills | named_for)
        if listed and len(gone) == len(listed):
            why = "measured-prose-gone"
        elif gone:
            why = "partly-gone"
        elif named_for:
            why = "retired-skill"
        else:
            continue
        lines.append({"kind": "candidate", "plugin": plugin, "case": name, "why": why,
                      "gone": gone, "skills": skills})
    by_file: dict[str, list[str]] = {}
    for name, entry in cases.items():
        for path in _listed(entry):
            by_file.setdefault(path, []).append(name)
    for path in sorted(by_file):
        names = sorted(by_file[path])
        core = sum(1 for n in names if cases[n].get("merge_only") is not True)
        lines.append({"kind": "measured", "plugin": plugin, "file": path, "count": len(names),
                      "core": core, "cases": names})
    return lines


def cmd_list(root: Path) -> int:
    loaded = [(plugin, plugin_root, load_mapping(plugin_root / "evals" / MAPPING)[0])
              for plugin, plugin_root in _corpora(root)]
    for plugin, plugin_root, doc in loaded:
        for line in report(plugin, plugin_root, doc.get("cases", {})):
            print(json.dumps(line))
    return 0


def _core_files(plugin_root: Path, cases: dict) -> set[str]:
    """Existing listed files that at least one core case lists."""
    return {p for entry in cases.values() if entry.get("merge_only") is not True
            for p in _listed(entry) if (plugin_root / p).exists()}


def _indent(text: str) -> int | None:
    match = re.search(r"\n( +)\S", text)
    return len(match.group(1)) if match else None


def _write_mapping(mapping_file: Path, doc: dict, original: str) -> None:
    text = json.dumps(doc, indent=_indent(original), ensure_ascii=original.isascii())
    if original.endswith("\n"):
        text += "\n"
    fd, tmp = tempfile.mkstemp(dir=mapping_file.parent, prefix=f".{MAPPING}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, mapping_file)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _bad_reason(reason: str) -> bool:
    return not reason.strip() or any(ord(c) < 0x20 or c in _LINE_BREAKS for c in reason)


def cmd_retire(root: Path, plugin: str, names: list[str], reasons: list[str]) -> int:
    for name in [plugin, *names]:
        if not NAME.match(name):
            raise Refusal("unsafe-name", f"{name!r} does not match {NAME.pattern}")
    if len(set(names)) != len(names):
        raise Refusal("duplicate-case", "a case is named more than once")
    if len(reasons) not in (1, len(names)):
        raise Refusal("reason-count", f"{len(reasons)} reasons for {len(names)} cases; give one or one per case")
    if any(_bad_reason(r) for r in reasons):
        raise Refusal("bad-reason", "a reason is blank or holds a line break or control character")
    plugin_root = root / "tools" / plugin / "plugins" / plugin
    evals = plugin_root / "evals"
    mapping_file = evals / MAPPING
    if not mapping_file.is_file():
        raise Refusal("no-corpus", f"{plugin} has no evals/{MAPPING}")
    doc, original = load_mapping(mapping_file)
    cases = doc.get("cases", {})
    for name in names:
        case_dir = evals / name
        if case_dir.is_symlink():
            raise Refusal("unsafe-name", f"{plugin}/{name} is a symlink")
        if not case_dir.is_dir() and name not in cases:
            raise Refusal("case-missing", f"{plugin}/{name} has no directory and no mapping entry")
    remaining = {n: e for n, e in cases.items() if n not in names}
    lost = sorted(_core_files(plugin_root, cases) - _core_files(plugin_root, remaining))
    if lost:
        raise Refusal("last-core-case", f"retiring would leave {', '.join(lost)} with no core case")
    if len(remaining) != len(cases):
        _write_mapping(mapping_file, {**doc, "cases": remaining}, original)
    for name in names:
        if (evals / name).is_dir():
            shutil.rmtree(evals / name)
    for i, name in enumerate(names):
        print(f"retired: {plugin}/{name} | {reasons[i if len(reasons) > 1 else 0]}")
    return 0


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="eval_retire.py", description="Find eval cases to retire, and retire them.")
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="print retirement candidates and per-file case counts")
    listing.add_argument("--root", required=True, type=Path)
    retire = sub.add_parser("retire", help="delete cases and their mapping entries")
    retire.add_argument("--root", required=True, type=Path)
    retire.add_argument("--plugin", required=True)
    retire.add_argument("--case", required=True, action="append", dest="cases")
    retire.add_argument("--reason", required=True, action="append", dest="reasons")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = _parse(argv)
    try:
        if args.command == "list":
            return cmd_list(args.root)
        return cmd_retire(args.root, args.plugin, args.cases, args.reasons)
    except Refusal as refusal:
        print(f"reason: {refusal.detail}", file=sys.stderr)
        print(f"reason-code: {refusal.code}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
