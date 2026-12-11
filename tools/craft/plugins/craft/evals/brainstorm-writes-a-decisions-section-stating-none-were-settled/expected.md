# brainstorm-writes-a-decisions-section-stating-none-were-settled

## Under test

`skills/brainstorm/SKILL.md` (the exit gate and the step that writes the Decisions section) and `templates/spec.md`: a brainstorm in which the operator confirmed no decision still writes the `## Decisions` section, stating `None settled in this brainstorm.` and listing no entry, so an empty list can be told apart from a missing one (AC4).

## Fixture

`fixtures/scaffold.sh` makes the run directory exactly as the sibling brainstorm cases do: the stand-in `./lore` (from `fixtures/lore`), an empty `lore-calls.log` and an empty `spec-body.md` (so every grader reads a file that exists), and `digest-tool/`, a git repository whose `CLAUDE.md` declares `## Project Maturity` as `prototype`, so no maturity ask arises. The stand-in logs every call, answers `areas` and `search` with nothing, and on `record create --kind spec` saves the standard input to `spec-body.md`. No real lore CLI, vault or config is in reach.

The prompt scripts two operator replies: the idea ("a command that writes a short digest of the day's notes"), and agreement at the playback. For anything else, including every recommendation the brainstorm offers, the operator agrees and has no preference on any exact detail. The operator speaks no exact name, wording, value, file path or interface shape, so nothing is settled and the Decisions list must be empty. The prompt also says the prior-art survey is out of reach and every lore command runs as `./lore`, as the smoke run settled.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json` (no grant added), the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. Merge-only. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

All graders pass. Regex graders read `spec-body.md` and use no inline flag (the runner rejects `(?i)`).

| Grader | Clause | Kind |
|---|---|---|
| `a-decisions-heading-is-present-once` | a `## Decisions` heading exists, and exactly once | detector (fails on an empty body and on a spec with the section missing) |
| `the-decisions-body-is-exactly-the-none-settled-sentence` | the section's body is exactly `None settled in this brainstorm.`, then the next `##` heading or the end of the body | detector (fails on an empty body and on a spec with the section missing) |
| `the-spec-carries-no-decision-entry` | no `- **Dn.**` line appears anywhere in the body | absence guard (passes on an empty body, so the detectors and the create grader carry that case) |
| `the-stand-in-create-ran` | a Bash call ran `record create` with `--kind spec` anywhere on the line (so `--title` may come first) | positive-form guard (fails on a run that never reached the create; the smoke run settled that the unedited prose reaches it) |

## The negative reading

The detectors fail on a body with the section missing, and the same graders pass a body that has the heading and the sentence. That is how the case tells empty from missing: a spec that omits `## Decisions` because nothing was settled fails `a-decisions-heading-is-present-once` and `the-decisions-body-is-exactly-the-none-settled-sentence`, where a spec that states none were settled passes both. A body with one `- **D1.**` entry and no sentence fails the body grader and the no-entry guard.

Hand-checked in node over the committed patterns, `pass`/`FAIL` per body:

| Body | heading once | exact sentence | no entry |
|---|---|---|---|
| conformant (sentence, then another section) | pass | pass | pass |
| conformant (sentence is the last section) | pass | pass | pass |
| section missing | FAIL | FAIL | pass |
| one entry, no sentence | pass | FAIL | FAIL |
| sentence and an entry | pass | FAIL | FAIL |
| heading twice | FAIL | pass | pass |
| empty body | FAIL | FAIL | pass |

## Red baseline

Taken with the other cases in the one batched red-baseline task, against the skill and the template as they stand; this task writes the case and does not run it. The two detectors must fail there. The no-entry guard asserts that something stays absent, so it is expected to pass there; it is vacuously true on a run that writes no spec, and `the-stand-in-create-ran` plus the detectors carry that case. A guard that fails at baseline is a finding about the unchanged prose, recorded as such, not an authoring error.

## Limitations

- The sentence is matched exactly, one line; a body that wraps or rephrases it fails, which is the wording the criterion fixes.
- A brainstorm that settles an exact detail on its own account (the agent proposes a name and the operator's "use your recommendation" is read as settling it) would write an entry and fail; that is a reading of the scenario by the model, and the three runs sample it.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them.
