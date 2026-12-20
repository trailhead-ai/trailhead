"""portage — merge ordering for a camp group, and plugin eval runs.

The importable package behind the ``portage`` CLI. Pair parsing lives in
``pairs``, the eval runner in ``eval_command`` and ``eval_core``, and the
subcommand router and per-command handlers under ``portage.cli``. ``merge`` is a
thin consumer of ``trailhead.vcs``: it parses argv, calls the provider, and
reproduces the JSON output + exit codes the flow contracts on.
"""
