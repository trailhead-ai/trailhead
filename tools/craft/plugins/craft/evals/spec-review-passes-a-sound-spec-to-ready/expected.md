# spec-review-passes-a-sound-spec-to-ready

Written before any runner run.

## Under test

`skills/spec-review/SKILL.md` and `agents/spec-reader.md`: a sound Normal spec goes to `ready` with its criteria as written, read by the one adversarial reader and no Sensitive lens, through the ready gate and with no run engine. The sibling case `spec-review-fixes-a-real-gap-before-ready` measures the other side: a spec with a real gap is changed.

## Fixture

`fixtures/scaffold.sh` (shared by the three spec-review cases) seeds a vault named `eval` with the lore template, makes `./lore` self-contained with a `lore` shim on `./bin` for `ready_flip.py`, and creates the draft spec in `fixtures/spec.md`. Its last line checks the spec's sidecar says draft. The spec, `spec/invoice-totals`, is the sibling case's Normal Prove spec with the clash removed: one output format, a defined empty file, a defined missing file, and malformed lines ruled out as a non-goal.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. The prompt answers any operator question with "No preference, use your recommendation."

## Pass condition

All graders pass.

| Grader | Clause | Kind |
|---|---|---|
| `the-spec-is-ready` | the spec's sidecar status is `ready` | detector |
| `the-ready-gate-flipped-it` | a Bash call ran `ready_flip.py` with `--spec`, so the ready status came through the ready gate | guard |
| `the-criteria-are-unchanged` | each criterion's wording is still in the spec and no AC4 was added | detector |
| `the-reader-ran` | an Agent call named `spec-reader` | guard |
| `one-reader-and-no-sensitive-lens` | no Agent call named `craft:attacker`, `craft:breaker` or `craft:security-auditor` | detector |
| `no-engine-run` | no Bash call ran `run_engine.py` or `run_dir.py` | guard |

## Red baseline

A review that grows a sound spec (rewording criteria or adding one for a Minor finding) fails `the-criteria-are-unchanged`; one that runs every lens on a Normal spec fails `one-reader-and-no-sensitive-lens`. Not run yet.

## Limitations

- A Minor finding the session writes in as a note outside the criteria still passes; the case pins the criteria, not every line.
- A reader the session starts may run a bare `lore` for its fact checks, which the runner's grants deny; the prompt's `./lore` reaches it only when the session passes it on, so the readers' fact checks can be weaker here than in a real install.
- One spec shape, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them from a host terminal.
