#!/usr/bin/env python3
"""Shared document-reading helpers for the spec gates: the sanctioned
verification-method vocabulary, the "carries visible content" bar, and the
end-of-document masked-region probe.

`criterion_gate` reads the method vocabulary and the content bar; `criterion_gate`,
`followups_gate` and `waiting_gate` read the probe. Each gate imports them from here
rather than redeclaring them, so two gates naming the same three methods, or deciding
whether a document ends inside an open fence, cannot disagree.

The sanctioned methods are exactly `automated-assertion`, `design-doc-review` and
`manual-check`.

`_is_meaningfully_nonempty` is the bar for required text: "empty" means carrying no
character beyond whitespace and Unicode format/control code points (category Cf/Cc),
not merely `str.strip()` producing an empty string, so an invisible-but-nonempty
payload (e.g. a lone U+200B ZERO WIDTH SPACE) does not satisfy it.

`_ends_inside_masked_region` reports whether a document ends inside an open fenced
code block or an open HTML comment, by reading back the state of
`covers_gate._mask_fenced_lines` rather than re-deriving its fence and comment state
machine.
"""

from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from covers_gate import _mask_fenced_lines  # noqa: E402

_SANCTIONED_METHODS = {"automated-assertion", "design-doc-review", "manual-check"}

# An inert probe line appended after the document's real lines to read back
# the sibling masker's own terminal state. It must not itself start a fence
# (```/~~~) or an HTML comment (<!--), or it would be mistaken for real structure.
_EOF_PROBE_LINE = "observation-gate: end-of-document probe — matches no gate pattern"

# Unicode categories that never carry visible content: Cf (format — e.g.
# U+200B ZERO WIDTH SPACE, ZWNJ/ZWJ, U+2060 WORD JOINER, U+FEFF BOM) and Cc
# (control). A string made entirely of these characters renders as nothing in
# any editor or terminal, but `str.isspace()` is False for them, so
# `str.strip()` alone treats such a string as non-empty.
_MEANINGLESS_CATEGORIES = {"Cf", "Cc"}


def _is_meaningfully_nonempty(text: str) -> bool:
    """Return whether `text` carries at least one character that is neither
    whitespace nor Unicode category Cf or Cc."""
    return any(
        not ch.isspace() and unicodedata.category(ch) not in _MEANINGLESS_CATEGORIES
        for ch in text
    )


def _ends_inside_masked_region(lines: list[str]) -> bool:
    """Return whether the document ends while `covers_gate._mask_fenced_lines`
    still considers itself inside an open fence or an open HTML comment.

    It calls the imported masker a second time, on `lines` plus one inert probe line
    that opens nothing and closes nothing, and reads back whether the masker marked
    the probe itself as masked: the probe is masked only if the masker carried an open
    fence or open comment into it from the lines before.
    """
    probed = _mask_fenced_lines(lines + [_EOF_PROBE_LINE])
    return probed[-1]
