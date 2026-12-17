# portage eval corpus

Behavioural eval cases for portage's own prose: the push checks and the merge skill.

Each runner case is a directory here, run by `claude plugin eval`. The case shape, how to
write and run one, and the sandbox it runs in are in `docs/eval-protocol.md` — read it
before adding a case. Results go in `tools/portage/MANUAL-EVAL.md`.

The corpus's runner cases are mapped to the prose they measure in this directory's
`eval-gate.json`. `merge-runs-the-merge-tier-gate` builds its run directory with the shared
`merge-tier-fixture-env.sh`. The build skill's use of the push checks is measured in craft's
corpus, where the build skill lives.
