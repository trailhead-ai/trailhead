"""The sandbox-write canary: what it asks of the runner.

The shipped case lives at ``<portage plugin>/eval-canary/sandbox-write`` — outside every
``evals/`` corpus, so mapping discovery and the corpus checks never see it — and is run
through the runner's ``--eval-dir eval-canary``. One run, on a cheap pinned model, whose
agent creates one file through its sandboxed Bash; ``file_exists`` grades it.
"""

from __future__ import annotations

from pathlib import Path

CASE = "sandbox-write"
EVAL_DIR = "eval-canary"
MODEL = "claude-haiku-5-5"
ALLOW_TOOLS = ("Bash(touch *)",)
MAX_COST_USD = 0.25
TIMEOUT_SECONDS = 120
RUN_JSON = "canary-run.json"
RUN_OUTPUT = "canary-run"


def plugin_dir() -> Path:
    return Path(__file__).resolve().parents[2]

