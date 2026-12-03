# checks-a-classed-check-is-offered-its-answers-at-once

## Under test

After a class is saved the same entry is offered its new class's answers at once, so a check is classified and answered in one visit, and the answer is saved on the revision the class save printed. The prose under test is `skills/checks/SKILL.md` (the walk-through after the list: the design in `docs/design/the-check-list-shows-gaps-first-and-lets-the-operator-classify-a-check.md`). Operator replies cannot be given interactively: a headless eval session never offers `AskUserQuestion`, and the runner has no multi-turn driver. As in the other `checks-*` cases, the prompt says the operator is not at the keyboard and gives their replies in their own words, in the order the walk asks for them. Stand-in scripts `./gather`, `./classify` and `./answer` replace the plugin's scripts: `./classify` and `./answer` append one line per call to `classify.log` and `answer.log` (the keys, the base revision, the mode and the contents of the words or means file, which they then delete). The graders read those logs and the issued commands, not the wording of the final message. The scaffold checks its own shims before the run.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, 3 runs, `-j 1`, `--scaffold`, grants as the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Bash, Write]`, `max_turns: 40`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs.
- Not run: eval runs are paused, so this case has no red or green result yet. It is run from a host terminal when they resume, first against the read-only prose that predates the classify choices, where it must fail.

## Pass condition

Every grader under `graders/` holds; each reads a stand-in log or the issued commands.

## Limitations

- One fixture, one prompt phrasing, one model tier, three runs.
- The replies are scripted in the prompt, so the case shows how the walk uses them, not how the live choice prompt behaves.
- The stand-in `./classify` is not the real writer; the real one is pinned by `tools/craft/tests/test_checklist_classify.py`.
