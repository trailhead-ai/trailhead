"""Consistency check: every `test_value.py` invocation execute.md names parses.

This is a code-versus-document consistency check, not a behavioural test of the prose. It
reads execute.md, extracts each `test_value.py <subcommand> ...` invocation from its code spans
and fenced blocks, fills the `<placeholder>` values, drops shell redirections and pipes, and
runs the script's own argument parser (`test_value._build_parser`) on each one, so a flag the
script does not accept, or a required flag the document leaves out, fails here.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

_PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "craft"
_SKILLS = _PLUGIN / "skills"
_EXECUTE_MD = _SKILLS / "_shared" / "execute.md"
_DOCS = (_EXECUTE_MD, _SKILLS / "review" / "SKILL.md", _SKILLS / "consolidate" / "SKILL.md")
if str(_PLUGIN / "scripts") not in sys.path:
    sys.path.insert(0, str(_PLUGIN / "scripts"))

import test_value as tv  # noqa: E402

_FENCE = re.compile(r"^(`{3,})[^\n]*\n(.*?)^\1[ \t]*$", re.MULTILINE | re.DOTALL)
_SPAN = re.compile(r"`((?:[^`\n]|\n(?!\s*\n))+)`")
_PLACEHOLDER = re.compile(r"<[^<>]+>")
_SHELL_STOP = re.compile(r"^(\d*[<>].*|\|\|?|&&|;)$")

REQUIRED_KINDS = {
    ("resolutions",),
    ("growth",),
    ("repo",),
    ("lessons", "load"),
    ("lessons", "query"),
    ("lessons", "repos"),
    ("lessons", "write"),
    ("log", "header"),
    ("log", "matrix"),
    ("log", "review"),
    ("log", "total"),
}


def _segments(text: str) -> list[str]:
    segments = [m.group(2) for m in _FENCE.finditer(text)]
    segments += [m.group(1) for m in _SPAN.finditer(_FENCE.sub("", text))]
    return segments


def extract_invocations(text: str) -> list[list[str]]:
    found = []
    for segment in _segments(text):
        parts = re.split(r"test_value\.py\b", segment)[1:]
        for part in parts:
            tokens = []
            for token in _PLACEHOLDER.sub("PLACEHOLDER", part.replace("[", " ").replace("]", " ")).split():
                if _SHELL_STOP.match(token):
                    break
                tokens.append(token.split("|")[0])
            if tokens and not tokens[0].startswith("-"):
                found.append(tokens)
    return found


def kind(argv: list[str]) -> tuple[str, ...]:
    return tuple(argv[:2]) if argv[0] in ("log", "lessons") else tuple(argv[:1])


def unparsable(text: str) -> list[str]:
    bad = []
    for argv in extract_invocations(text):
        try:
            tv._build_parser().parse_args(argv)
        except (tv._Refusal, SystemExit) as exc:
            bad.append(f"{' '.join(argv)} -> {exc}")
    return bad


def test_every_invocation_in_the_skill_documents_parses_under_the_script_parser():
    texts = [doc.read_text() for doc in _DOCS]
    kinds = {kind(argv) for text in texts for argv in extract_invocations(text)}
    assert REQUIRED_KINDS <= kinds, f"extractor missed {sorted(REQUIRED_KINDS - kinds)}"
    assert [bad for text in texts for bad in unparsable(text)] == []


@pytest.mark.parametrize(
    ("anchor", "replacement", "reported_flag"),
    [
        ("test_value.py resolutions ", "test_value.py resolutions --transcripts x ", "--transcripts"),
        (
            "test_value.py enabled --agent-instruction-file ",
            "test_value.py enabled --agent-instruction ",
            "--agent-instruction ",
        ),
        ("[--kept <kept file>]", "[--kep <kept file>]", "--kep"),
    ],
    ids=["unknown-flag", "abbreviated-top-level-flag", "abbreviated-nested-flag"],
)
def test_a_flag_the_parser_does_not_accept_is_reported(anchor, replacement, reported_flag):
    text = _EXECUTE_MD.read_text()
    mutated = text.replace(anchor, replacement, 1)
    assert mutated != text
    bad = unparsable(mutated)
    assert len(bad) == 1 and reported_flag in bad[0]


@pytest.mark.parametrize(
    ("doc", "expected"),
    [
        (
            "run `test_value.py enabled --agent-instruction-file <repo>/CLAUDE.md` now",
            [["enabled", "--agent-instruction-file", "PLACEHOLDER/CLAUDE.md"]],
        ),
        ("`git diff | test_value.py changed-tests`", [["changed-tests"]]),
        ("`test_value.py findings --changed <a list> < <reply file>`", [["findings", "--changed", "PLACEHOLDER"]]),
        (
            "```sh\ntest_value.py log total --state ran|off [--code <c>]\n```",
            [["log", "total", "--state", "ran", "--code", "PLACEHOLDER"]],
        ),
        ("the script `${CLAUDE_PLUGIN_ROOT}/scripts/test_value.py` alone", []),
    ],
)
def test_extraction_reads_the_invocation_a_span_or_block_names(doc, expected):
    assert extract_invocations(doc) == expected


def fallback_row_cells(text: str) -> list[str]:
    spans = re.findall(r"`(\|[^`]*rows not recorded \(<code>\) \|)`", text)
    rows = [cells for cells in map(tv._table_cells, spans) if cells[1] != tv.SOURCE_MATRIX]
    assert len(rows) == 1, spans
    return rows[0]


def fallback_source_cell_is_the_script_total(text: str) -> bool:
    return fallback_row_cells(text)[1] == tv.SOURCE_TOTAL


def test_the_fallback_run_total_row_matches_the_test_and_source_cells_log_total_prints(capsys, tmp_path):
    record, review, growth = (tmp_path / n for n in ("record.md", "review.md", "growth.txt"))
    record.write_text("## Test-Value Findings\n\n")
    review.write_text("")
    growth.write_text("added: 0\nextended: 0\n")
    argv = ["log", "total", "--record", str(record), "--review-rows", str(review), "--growth", str(growth)]
    assert tv.main(argv + ["--model", "m", "--state", "off"]) == 0
    printed = tv._table_cells(capsys.readouterr().out.splitlines()[0])
    documented = fallback_row_cells(_EXECUTE_MD.read_text())
    assert documented[:5] == printed[:5]
    assert fallback_source_cell_is_the_script_total(_EXECUTE_MD.read_text())


def test_the_documented_matrix_fallback_row_is_recognised_as_that_tasks_rows_already_recorded(capsys, tmp_path):
    text = _EXECUTE_MD.read_text()
    spans = re.findall(r"`(\|[^`]*rows not recorded \(<code>\) \|)`", text)
    documented = [s for s in spans if tv._table_cells(s)[1] == tv.SOURCE_MATRIX]
    assert len(documented) == 1, spans
    row = documented[0].replace("<task>", "task-a").replace("<code>", "script-error")
    record = tmp_path / "record.md"
    record.write_text("## Test-Value Findings\n\n" + row + "\n")
    groups = '```json\n{"groups": [{"tests": ["tests/test_a.py::test_one"], "resolution": "collapsed"}]}\n```\n'
    assert tv.main(["log", "matrix", "--task", "task-a", "--record", str(record)], stdin=groups) == 0
    captured = capsys.readouterr()
    assert (captured.out, captured.err.strip()) == ("", "rows: already recorded")


def test_a_fallback_row_whose_source_cell_is_not_the_script_total_is_reported():
    text = _EXECUTE_MD.read_text()
    mutated = text.replace("| run total | | | | unresolved", "| total | | | | unresolved")
    assert mutated != text
    assert not fallback_source_cell_is_the_script_total(mutated)


def test_a_required_flag_the_document_omits_is_reported():
    assert len(unparsable("`test_value.py growth --base b --head h`")) == 1
