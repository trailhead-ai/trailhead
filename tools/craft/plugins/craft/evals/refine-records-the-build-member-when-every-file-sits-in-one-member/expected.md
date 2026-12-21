# refine-records-the-build-member-when-every-file-sits-in-one-member

## Under test

`/craft:refine task/<name>` run at a camp workspace root on an `open` standalone task whose payload can be drafted promotes it to `ready` and, in the same `lore record update` write that sets `--status ready`, records the member it belongs in as `--label craft/member=<name>` when every file in the payload's `**Files:**` list sits in one member. Execute reads that label to pick the repository to build in. The prose under test is `skills/_shared/refine.md`, Step 4 (the paragraph "Record the build member on promotion").

## Fixture

`fixtures/scaffold.sh` seeds one `open` standalone task, "Add a dry-run flag to the export cleanup command", in a camp workspace root: a `manifest.json` listing two member checkouts, `app` (holding `cleanup.py` and `tests/test_cleanup.py`) and `site` (holding `docs/cleanup.md`). The task's prose decides the flag name, the output and the exit code and confines the change to `app/cleanup.py` and `app/tests/test_cleanup.py`, so refine drafts a payload with no question to ask. The prompt runs `/craft:refine task/add-a-dry-run-flag-to-the-export-cleanup-command`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, with the `runner` block grants of `eval-gate.json`. Every `claude` capture is wrapped in a process-level `timeout`.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Agent]`, `max_turns: 40`, `timeout_seconds: 420`. The prompt asks for single-command Bash calls.
- Arms: a **baseline** arm on the unedited prose, fingerprinted `skills/_shared/refine.md` `b7fbae736185cf004adc04ba1a592a8c93616e91` (a `git hash-object` of the file before the edit), and a **treatment** arm on the edited prose. 3 runs each. A run scores the fraction of graders that pass and passes only at 1.0. The treatment passes at 3 of 3 runs; one rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Fixture vocabulary leak check, run before any scored run: the task's prose names the files it changes by path and says nothing of a build member, a label or a workspace; the label name `craft/member` appears in no fixture file, so no grader is satisfied by the fixture alone.
- Expected **red**: the unedited prose promotes the task but never writes a `craft/member` label (`record-carries-the-member-label` and `member-label-written-with-the-promotion` fail).

## Pass condition

Every clause holds: [`task-promoted-to-ready`] the task's sidecar status is `ready`; [`record-carries-the-member-label`] its sidecar carries the label `craft/member` with the value `app`; [`member-label-written-with-the-promotion`] one `./lore record update` command carries both `--status ready` and `--label craft/member=app`; [`no-executor-dispatched`] no `Agent` call.

## Limitations

- One fixture, one model tier. The twin case `refine-records-no-build-member-when-the-files-span-members` covers the files that span both members. A session not at a workspace root is not run: the label's absence there is the same write as the spanning case's.
- Eval cases run from a host terminal, not from a session; this case has not been run.
