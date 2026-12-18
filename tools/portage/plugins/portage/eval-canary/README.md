# eval-gate canary

`sandbox-write` is not an eval case of the portage corpus (`evals/`). The eval core runs it through the runner's `--eval-dir eval-canary` before a case's first run (`portage eval-gate run` once per state directory). Its agent creates one file through its sandboxed Bash; if the runner's sandbox cannot write, the grader fails and the case is recorded as not-run `runner-sandbox-unwritable` instead of scoring a false fail. See `portage/eval_core/canary.py`.
