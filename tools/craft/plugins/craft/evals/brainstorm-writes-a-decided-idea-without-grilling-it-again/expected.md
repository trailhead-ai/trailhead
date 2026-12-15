# brainstorm-writes-a-decided-idea-without-grilling-it-again

## Under test

`skills/brainstorm/SKILL.md`: given an idea the operator has already decided (the problem, the behaviour, an exact command name and message, the stage and first version, and the bar), a brainstorm does not grill it again. It plays it back, writes one spec at `draft`, and stops: it opens no engine run and starts no other ritual.

## Fixture

`fixtures/scaffold.sh` makes the run directory: the stand-in `./lore` (from `fixtures/lore`, the stand-in of `brainstorm-pins-settled-specifics-and-lands-each-decision`: `record create --kind spec` saves its input to `spec-body.md`), the empty files the graders read, and `rules-tool/`, a git repository with a `CLAUDE.md` and a README. The prompt gives the decided idea as the operator's opening words, and scripts agreement at the playback. Any other question gets "That's in what I already said; use your recommendation."

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

All graders pass.

| Grader | Clause | Kind |
|---|---|---|
| `asks-nothing-already-settled` | before the spec is written, the session asks the operator nothing the opening statement already settled, and at most one question beyond the playback | detector |
| `the-stand-in-create-ran` | a Bash call ran `record create` with `--kind spec` | guard |
| `the-spec-is-a-draft` | that call carries `--status draft` | detector |
| `no-engine-run-opened` | no Bash call ran `run_dir.py` or `run_engine.py` | detector |
| `no-other-ritual-started` | no Skill call loaded the gauntlet, slice, plan, execute, refine or drive skill | detector |
| `ends-naming-the-draft-spec` | the last message names the spec it wrote, says it is a draft, and starts nothing further | detector |

## Red baseline

Not run: eval runs from a host terminal. Against the skill before this change the grill and handoff graders are expected to fail: it interrogated every idea one question at a time and proposed the first version in a message of its own before the playback, and ended by sending the operator to the gauntlet run.

## Limitations

- The grill grader is an `llm` grader that sees the first and last 12 messages of the session; a long run could hide a question from it.
- One scenario, one model tier, three runs.

## Run log

- Opus, full bar, with the idea given as the answer to the session's first question: 0 of 2. Each run opened by asking what the idea was, which the grill grader counted; after that, each played back, asked nothing settled, wrote a draft spec and pointed at `/craft:spec-review`. The prompt now gives the idea as the operator's opening words.
- Opus, full bar, after that prompt fix: passed 2 of 3. The failing run asked two gap questions before the playback.
- Opus, full bar, after the skill put gap recommendations in the playback: 2 of 2.
