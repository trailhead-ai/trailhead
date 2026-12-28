"""Shared `repo:pr_number[:extra]` pair parsing for the portage CLI.

The ``merge`` subcommand takes positional ``repo:pr_number:member_name`` tokens
on argv; it rejects a 2-field pair itself rather than back-filling a guessed
member name, since a wrong guess silently corrupts ``merge_order`` keying. The
rule here -- at least a repo and a pr_number field, pr_number all-digits -- exits
2 with a clean stderr message on malformity rather than raising a raw exception.
The field count is the caller's via ``max_parts``, and any extra fields beyond
repo/pr_number are the caller's to interpret. The digit check itself delegates to
``trailhead.vcs.github.validate_pr_number`` (imported lazily inside
``split_pair``, since the CLI imports this module before ``trailhead`` is
guaranteed importable) so there is one place that defines "what a valid
pr_number looks like".
"""

from __future__ import annotations


class PairFormatError(Exception):
    """Raised when a `repo:pr_number[:extra]` token fails to parse or validate."""


def split_pair(token: str, *, max_parts: int = 2) -> tuple[str, ...]:
    """Split and validate a `repo:pr_number[:extra...]` token.

    Splits on ':' into at most `max_parts` fields, requires at least a repo
    and a pr_number field, and validates pr_number is all-digits. Returns the
    split fields as a tuple (its length is 2 or, when `max_parts` > 2 and the
    input has more fields, up to `max_parts`). Raises PairFormatError on any
    violation; callers print the message to stderr and exit 2.
    """
    from trailhead.vcs.github import InvalidInputError, validate_pr_number

    parts = token.split(":", max_parts - 1)
    if len(parts) < 2:
        raise PairFormatError(f"bad pair format {token!r} (expected repo:pr_number)")
    pr_number = parts[1]
    try:
        validate_pr_number(pr_number)
    except InvalidInputError as exc:
        raise PairFormatError(str(exc)) from exc
    return tuple(parts)
