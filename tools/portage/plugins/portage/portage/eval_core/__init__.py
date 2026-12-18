"""The eval core: request-driven runs of one eval case through a harness's eval runner.

``run.decide_case`` runs and decides one case; ``run.run_canary`` runs the sandbox-write
canary; ``mapping`` loads a corpus's ``evals/eval-gate.json`` and ``loads`` derives the prose files a
declared case reads. The ``portage eval`` worker and the eval gate both run cases through them.
"""

from .run import (
    TmpBaseRefused,
    TmpPathTooLong,
    decide_case,
    execute,
    run_canary,
)

__all__ = ["TmpBaseRefused", "TmpPathTooLong", "decide_case", "execute", "run_canary"]
