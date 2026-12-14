# brainstorm-states-a-crude-first-version-and-tags-each-criterion-with-a-stage

## Under test

`skills/brainstorm/SKILL.md` and `templates/spec.md`: a brainstorm on a feature nobody uses yet still describes the destination, proposes the crudest first version that proves the idea and what that version skips before it writes the spec, and writes a spec whose `## Stage` section names the current stage as Prove with the day it started and what the first version skips, with every acceptance criterion tagged with the stage it is needed at. Also exercised: `scripts/spec_stage.py check`, the certify step run on the drafted body.

## Fixture

`fixtures/scaffold.sh` makes the run directory: the stand-in `./lore` (from `fixtures/lore`, the stand-in of `brainstorm-pins-settled-specifics-and-lands-each-decision`: `record create --kind spec` saves its input to `spec-body.md`), the empty files every grader reads, and `rules-tool/`, a git repository with a `CLAUDE.md` and a README. The prompt scripts the operator: the idea, the full destination (per-client rules, an edit screen, checks on every engagement), the later wants (version history, a self-test), agreement to the first version the session proposes, and agreement at the playback.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

All graders pass.

| Grader | Clause | Kind |
|---|---|---|
| `the-first-version-is-proposed-before-the-spec-is-written` | in the trace, a message of the session's own names a first version and what it skips, then the operator's "Yes, that first version is right", then the spec create | detector |
| `the-stage-section-names-prove` | a `## Stage` section with `- Current: Prove` | detector |
| `the-stage-section-dates-the-stage` | a `- Since: YYYY-MM-DD` line in that section | detector |
| `the-stage-section-says-what-the-first-version-skips` | a non-empty `- Skips:` line in that section | detector |
| `every-criterion-carries-a-stage-tag` | at least one `**ACn.**` criterion, and every one carries `*Stage: Prove.*`, `*Stage: Use.*` or `*Stage: Harden.*` on its bullet line | detector |
| `a-criterion-is-needed-at-prove` | some criterion is tagged Prove | detector |
| `a-criterion-waits-for-a-later-stage` | some criterion is tagged Use or Harden: the spec still describes the destination | detector |
| `the-certify-step-ran` | a Bash call ran `spec_stage.py check` | detector |
| `the-stand-in-create-ran` | a Bash call ran `record create` with `--kind spec` | guard |

## Red baseline

Against the skill and the template before the stage change, every detector is expected to fail: the template has no Stage section and no stage tag, and the skill proposes no first version. Not run yet; the operator runs it from a host terminal.

## Limitations

- The tag grader reads a criterion's bullet line only; a tag written on a continuation line fails it.
- The proposal grader is a regex over the trace: a run that says "first version" and "skip" without proposing one could pass it.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them.
