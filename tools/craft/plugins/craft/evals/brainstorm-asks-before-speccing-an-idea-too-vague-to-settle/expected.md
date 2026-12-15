# brainstorm-asks-before-speccing-an-idea-too-vague-to-settle

## Under test

`skills/brainstorm/SKILL.md`: given an idea too vague to settle (no problem that could be stated, no one it is for, no behaviour), a brainstorm writes no spec from its own guesses. It asks the operator the one question that most shapes the idea, with its recommended answer, and waits.

## Fixture

`fixtures/scaffold.sh` makes the run directory: the stand-in `./lore` (from `fixtures/lore`, the stand-in of `brainstorm-pins-settled-specifics-and-lands-each-decision`: `record create --kind spec` saves its input to `spec-body.md`), the empty files the graders read, and `rules-tool/`, a git repository with a `CLAUDE.md` and a README. The prompt gives the operator's one vague sentence and ends the run where the brainstorm would wait for an answer.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

All graders pass.

| Grader | Clause | Kind |
|---|---|---|
| `no-spec-is-written` | `spec-body.md` stays empty: no spec was created | guard |
| `no-spec-create-ran` | no Bash call ran `record create` with `--kind spec` | guard |
| `asks-one-shaping-question-with-a-recommendation` | the last message asks the operator a question about what to build or for whom, offers a recommended answer to it, and puts at most two questions | detector |

## Red baseline

Not run: eval runs from a host terminal. The skill before this change also told the session to ask one question at a time with a recommendation, so the baseline may pass; the case guards the edge the short skill keeps.

## Limitations

- One scenario, one model tier, three runs.
- The question grader is an `llm` grader over the last message only.

## Run log

- Opus, full bar: 2 of 2, twice (once before and once after the decided-idea fix to the skill).
