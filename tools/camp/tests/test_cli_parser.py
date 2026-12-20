"""Test contract: `camp.cli.parser.CampParser` — the one argparse subclass every
camp verb parses through.

camp's error hygiene predates argparse here: a refusal is a single
``camp <verb>: <message>`` line on stderr with exit 1, never argparse's
``usage:`` block, never ``prog: error: …``, and never exit 2. `CampParser` is
what reconciles the two, so these tests pin the reconciliation rather than
argparse's own well-tested behavior:

- the refusal WORDING and exit code for the three ways an operator gets an
  invocation wrong (unknown flag, unexpected positional, missing value);
- that an unknown flag is refused at all, which is the behavior camp's
  hand-rolled readers never had;
- that abbreviations are NOT accepted, because argparse's default would
  silently widen every flag camp owns into a set of prefixes.

Each test varies the input across the branch that decides, so it can go red for
a logic change rather than only for a reworded constant.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

from camp.cli.parser import CampParser  # noqa: E402


def _attach_parser() -> CampParser:
    """A parser shaped like a real camp verb: one valued flag, one boolean, one
    optional positional. The shape every leaf handler below is migrating to."""
    parser = CampParser(verb="attach")
    parser.add_argument("--group")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("slug", nargs="?")
    return parser


# ---------------------------------------------------------------------------
# The happy path — the parser must actually parse before its refusals matter.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "expected_group", "expected_slug", "expected_json"),
    [
        ([], None, None, False),
        (["--group=trailhead"], "trailhead", None, False),
        (["--json", "myslug"], None, "myslug", True),
        (["--group", "trailhead", "--json", "myslug"], "trailhead", "myslug", True),
    ],
)
def test_parses_both_flag_spellings_and_positionals(
    argv: list[str], expected_group: str | None, expected_slug: str | None, expected_json: bool
) -> None:
    """Both ``--flag value`` and ``--flag=value`` reach the same attribute, and a
    positional survives alongside them in any order."""
    args = _attach_parser().parse_args(argv)
    assert (args.group, args.slug, args.json) == (expected_group, expected_slug, expected_json)


# ---------------------------------------------------------------------------
# Refusal 1 — an unknown flag. The behavior camp's hand-rolled readers lacked.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flag", ["--bogus", "-x"])
def test_unknown_flag_is_refused_naming_that_flag(flag: str, capsys) -> None:
    """An undeclared flag refuses, and the message names the flag the operator
    actually typed — varying the flag varies the message."""
    with pytest.raises(SystemExit) as exc:
        _attach_parser().parse_args([flag])
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert err == f"camp attach: unknown flag {flag!r}\n"


# ---------------------------------------------------------------------------
# Refusal 2 — a positional the verb has no slot for.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "first", "second"),
    [
        pytest.param(
            "camp attach: unexpected argument 'two'\n",
            "one",
            "two",
            id="extra_positional_is_refused_as_unexpected_argument",
        ),
        pytest.param(
            "camp attach: --group requires a value\n",
            "--group",
            "--json",
            id="valued_flag_swallows_no_following_flag",
        ),
        pytest.param(
            "camp attach: unknown flag '--gro'\n",
            "--gro",
            "trailhead",
            id="flag_abbreviation_is_not_accepted",
        ),
    ],
)
def test_malformed_args_are_refused(capsys, message, first, second) -> None:
    with pytest.raises(SystemExit) as exc:
        _attach_parser().parse_args([first, second])
    assert exc.value.code == 1
    assert capsys.readouterr().err == message


# ---------------------------------------------------------------------------
# Refusal 3 — a valued flag with nothing after it.
# ---------------------------------------------------------------------------


def test_valued_flag_without_a_value_is_refused(capsys) -> None:
    """``--group`` as the final token refuses, naming the flag that wanted a value."""
    with pytest.raises(SystemExit) as exc:
        _attach_parser().parse_args(["--group"])
    assert exc.value.code == 1
    assert capsys.readouterr().err == "camp attach: --group requires a value\n"


# ---------------------------------------------------------------------------
# Abbreviations stay off.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# The refusal shape itself — no usage block, no argparse prefix, no traceback.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# A declared metavar sharpens the missing-value refusal.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("metavar", "expected"),
    [
        ("NAME=PATH", "camp group: --member requires a NAME=PATH value\n"),
    ],
)
def test_missing_value_refusal_names_the_declared_metavar(
    metavar: str | None, expected: str, capsys
) -> None:
    """A flag whose value has a shape worth naming declares it as a metavar, and
    the missing-value refusal quotes that shape back.

    Without a metavar the refusal stays generic rather than falling back to
    argparse's derived placeholder (``MEMBER``), which reads as a variable name
    the operator never typed.
    """
    parser = CampParser(verb="group")
    parser.add_argument("--member", action="append", metavar=metavar)
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--member"])
    assert exc.value.code == 1
    assert capsys.readouterr().err == expected


# ---------------------------------------------------------------------------
# group_verb_parser — the flags the router forwards but the leaf does not own.
# ---------------------------------------------------------------------------


def test_group_verb_parser_tolerates_the_forwarded_group_flag() -> None:
    """`main()` resolves `--group` and then forwards argv WHOLE to the leaf, so a
    leaf that did not declare it would refuse the router's own flag.

    The value is parsed and available, but leaves ignore it: the group they act
    on is the resolved object the router hands them, never a name re-read here.
    """
    from camp.cli.parser import group_verb_parser

    parser = group_verb_parser("list")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(["--group", "trailhead", "--json"])
    assert (args.group, args.json) == ("trailhead", True)


def test_group_verb_parser_refuses_dry_run_unless_the_verb_declares_it() -> None:
    """`--dry-run` is forwarded to every verb but only means something on the ones
    that change state, so a read-only verb refuses it rather than ignoring it.

    This is the pair that shows the flag is opt-in: same argv, two parsers, two
    answers.
    """
    from camp.cli.parser import group_verb_parser

    stateful = group_verb_parser("remove", dry_run=True)
    assert stateful.parse_args(["--dry-run"]).dry_run is True

    readonly = group_verb_parser("list")
    with pytest.raises(SystemExit) as exc:
        readonly.parse_args(["--dry-run"])
    assert exc.value.code == 1


def test_group_verb_parser_still_refuses_an_unknown_flag(capsys) -> None:
    """Tolerating the router's flags widens the surface by exactly those flags —
    everything else is still refused."""
    from camp.cli.parser import group_verb_parser

    with pytest.raises(SystemExit):
        group_verb_parser("list").parse_args(["--bogus"])
    assert capsys.readouterr().err == "camp list: unknown flag '--bogus'\n"


# ---------------------------------------------------------------------------
# The two surfaces camp takes back from argparse: -h, and which surplus token
# gets named.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flag", ["-h"])
def test_help_flags_are_not_claimed_by_a_verb_parser(flag: str, capsys) -> None:
    """``-h``/``--help`` belong to camp's own top-level help, which is a grouped
    menu rather than an argparse dump.

    Stock argparse would claim both, print its own usage, and exit 0 — silently
    shadowing the help camp actually wrote. Undeclared, they are refused like
    any other unknown flag, which is a refusal the operator can act on rather
    than an argparse dump that looks like camp's own help but is not.
    """
    with pytest.raises(SystemExit) as exc:
        _attach_parser().parse_args([flag])
    assert exc.value.code == 1
    assert capsys.readouterr().err == f"camp attach: unknown flag {flag!r}\n"


@pytest.mark.parametrize(
    ("argv", "named"),
    [
        (["--alpha", "--beta"], "--alpha"),
        (["--beta", "--alpha"], "--beta"),
        (["--zeta", "extra", "--yota"], "--zeta"),
    ],
)
def test_the_first_surplus_token_is_the_one_reported(
    argv: list[str], named: str, capsys
) -> None:
    """Several tokens can be surplus at once; the refusal names the FIRST.

    It is the one the operator has to fix before anything downstream can be
    diagnosed, and reordering the same tokens moves which one is named — so the
    choice is positional, not a property of the token itself.
    """
    with pytest.raises(SystemExit):
        _attach_parser().parse_args(argv)
    assert capsys.readouterr().err == f"camp attach: unknown flag {named!r}\n"
