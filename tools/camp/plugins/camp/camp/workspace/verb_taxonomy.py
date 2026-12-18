"""Single source of truth for camp's verb dispatch taxonomy.

Both entry points — cli/camp (`_dispatch_group_command`) and spine.main — consult
these tables instead of inlining the verb literals, so adding or renaming a verb is a
one-place edit (no drift across the two dispatchers, RESERVED, and the group-aware
router).

Tables:
  VERB_ALIASES     — short alias → canonical verb (rm→remove, ls→list). Consulted
                     by both dispatchers via canonical_verb() before dispatch, so the
                     rest of the dispatch machinery only ever sees canonical names.
  NEEDS_GROUP_VERBS — verbs whose real behavior lives on the group-aware path in
                      cli/camp; reaching them via spine.main means no group
                      resolved, so spine emits a "configure / pass --group" error.
"""

from __future__ import annotations

# Short aliases → their canonical verb. Consulted by both dispatchers via
# canonical_verb() before dispatch; the rest of the dispatch machinery only
# ever sees the canonical name.
VERB_ALIASES: dict[str, str] = {
    "rm": "remove",
    "ls": "list",
}


def canonical_verb(verb: str) -> str:
    """Return the canonical verb for an alias, or the verb unchanged."""
    return VERB_ALIASES.get(verb, verb)


# Verbs whose real implementation requires a resolved group (the group-aware path
# in cli/camp). When spine.main is reached for one of these, no group resolved —
# emit the per-verb "needs a group" error. Two message shapes, by historical
# wording: "new"/"setup" point the user at configuring a group; the rest emit the
# standard "pass --group" error.
#
# `attach` and `stop` are deliberately ABSENT: each resolves its own group
# (`cli/session.py`'s `_resolve_group_for_attach`) and prints this same
# needs-group message itself when none resolves, so spine dispatches them
# directly.
NEEDS_GROUP_VERBS = frozenset({"new", "remove", "pwd", "activate", "setup"})

_NEEDS_GROUP_CONFIGURE = frozenset({"new", "setup"})


def needs_group_message(verb: str) -> str:
    """Return the exact spine-fallback error message for a NEEDS_GROUP verb."""
    if verb in _NEEDS_GROUP_CONFIGURE:
        return (
            f"camp {verb}: no camp group resolves from this directory.\n"
            "  Run 'camp group <name> --member NAME=PATH ...' to configure one, "
            "or pass --group <name>."
        )
    return (
        f"camp {verb}: no group resolved from cwd — "
        "pass --group <name> or run from inside a group member directory"
    )


def bare_slug_message(token: str) -> str:
    """Return the standard 'bare slug dispatch removed' error for a stray token.

    Bare-slug dispatch (`camp foo` meaning the slug `foo`) is gone; any
    non-RESERVED, non-verb token errors with this message. Both dispatchers
    (cli/camp's group-aware router and spine.main's fallback) emit it, so it lives
    here as the single source of truth rather than being duplicated.
    """
    return (
        f"camp: bare slug dispatch is no longer supported.\n"
        f"  Use 'camp new {token}' to create or enter a workspace."
    )
