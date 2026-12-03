"""The eval protocol must name the version and the not-run reasons the eval command actually has.

The expected values come from ``portage.eval_command.request``; nothing is retyped here. This is a
code-vs-document consistency check (wiring), not a behavioural claim about the prose.
"""

import argparse
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "portage" / "plugins" / "portage"))

from portage.cli import eval_cmd  # noqa: E402
from portage.eval_command import request  # noqa: E402

PROTOCOL = ROOT / "docs" / "eval-protocol.md"
REQUIRE_VERSION = re.compile(r"--require-version[ =](\d+)")
REQUEST_OPTION_DOCUMENTS = ["docs/eval-protocol.md", "tools/craft/plugins/craft/agents/executor.md"]


def _protocol() -> str:
    return PROTOCOL.read_text()


def test_protocol_requires_the_eval_command_version():
    required = {int(n) for n in REQUIRE_VERSION.findall(_protocol())}
    assert required == {request.EVAL_COMMAND_VERSION}


@pytest.mark.parametrize("reasons", [request.STOP_AND_REPORT_REASONS, request.RESUBMIT_REASONS],
                         ids=["stop-and-report", "resubmit"])
def test_protocol_names_every_reason(reasons):
    text = _protocol()
    missing = [r for r in reasons if f"`{r}`" not in text]
    assert not missing


def _start_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    eval_cmd.add_eval_subparser(parser.add_subparsers(dest="command"))
    return parser


def test_every_request_option_is_one_the_start_parser_accepts():
    parser = _start_parser()
    for option in eval_cmd.REQUEST_OPTIONS:
        parsed = parser.parse_args(["eval", "start", "--plugin", "x", "--case", "c", option])
        assert getattr(parsed, option.removeprefix("--").replace("-", "_")) is True


@pytest.mark.parametrize("document", REQUEST_OPTION_DOCUMENTS)
def test_document_names_every_request_option(document):  # inert-gate: allow code-vs-document wiring check, expected set derived from the eval command constant
    """Code-against-document consistency check (wiring): the option set is read from the eval command's own
    constant and the document must name each in backticks. It does not check that the prose explains when to
    use an option."""
    text = (ROOT / document).read_text()
    missing = [o for o in eval_cmd.REQUEST_OPTIONS if f"`{o}`" not in text]
    assert not missing
