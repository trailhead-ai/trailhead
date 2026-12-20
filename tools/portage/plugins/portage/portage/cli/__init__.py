"""The `portage` CLI package: the subcommand router and per-command handlers.

``dispatch`` builds the argparse tree and routes; each sibling module owns one
command (``pr`` for merge, ``eval_cmd`` for eval) — its ``add_*`` function registers
the subcommand and wires its handler. ``get_provider`` is imported at the merge
module's top level so tests can patch it (dependency injection, no network / gh / git
touched).
"""
