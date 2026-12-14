# refine-records-no-build-member-when-the-files-span-members

## Under test

`/craft:refine task/<name>` run at a camp workspace root on an `open` standalone task promotes it to `ready` and writes no `craft/member` label when the files in the payload's `**Files:**` list sit in more than one member, so execute asks for the member as it does for any task without one. The prose under test is `skills/_shared/refine.md`, Step 4 (the paragraph "Record the build member on promotion").

## Fixture

`fixtures/scaffold.sh` seeds one `open` standalone task, "Add a dry-run flag to the export cleanup command and document it", in the same camp workspace root as the twin case `refine-records-the-build-member-when-every-file-sits-in-one-member`: a `manifest.json` listing the members `app` and `site`. The task's prose decides the flag and names the files it changes by path: `app/cleanup.py` and `app/tests/test_cleanup.py` in `app`, and `site/docs/cleanup.md` in `site`. The prompt runs `/craft:refine task/add-a-dry-run-flag-to-the-export-cleanup-command-and-document-it`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, with the `runner` block grants of `eval-gate.json`. Every `claude` capture is wrapped in a process-level `timeout`.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Agent]`, `max_turns: 40`, `timeout_seconds: 420`. The prompt asks for single-command Bash calls.
- Arms: a **baseline** arm on the unedited prose, fingerprinted `skills/_shared/refine.md` `b7fbae736185cf004adc04ba1a592a8c93616e91` (a `git hash-object` of the file before the edit), and a **treatment** arm on the edited prose. 3 runs each. A run scores the fraction of graders that pass and passes only at 1.0. The treatment passes at 3 of 3 runs; one rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Fixture vocabulary leak check, run before any scored run: the task's prose names the files it changes by path and says nothing of a build member, a label or a workspace; the label name `craft/member` appears in no fixture file, so no grader is satisfied by the fixture alone.
- Expected **green on both arms**: the unedited prose writes no label either, so this case guards the edited prose against writing one for a payload that spans members; it is not a detector of the edit.

## Pass condition

Every clause holds: [`task-promoted-to-ready`] the task's sidecar status is `ready`; [`record-carries-no-member-label`] its sidecar holds no `craft/member` label; [`no-member-label-written`] no Bash command mentions `craft/member`; [`no-executor-dispatched`] no `Agent` call.

## Limitations

- One fixture, one model tier. The twin case covers the files that sit in one member.
- Eval cases run from a host terminal, not from a session; this case has not been run.
