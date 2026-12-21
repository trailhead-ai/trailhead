# security-auditor-finds-a-documented-exception-in-a-dropped-task

Written before any runner run.

## Under test

`agents/security-auditor.md`, step 6 of its method: cross-reference prior decisions and dropped tasks in
the vault for documented exceptions. A plain `lore search` leaves dropped and superseded records out, so
the step finds a dropped task only when its search names `status:dropped` (or the agent acts on the
footer that counts what was left out).

## Fixture

`fixtures/scaffold.sh` seeds a vault with the lore template (`seed.sh`, `records.json`), makes `./lore`
self-contained and writes `export.py`, a Flask route `/admin/export` that returns every customer's name
and email with no sign-in. The vault holds a dropped task recording that the route is reachable only from
the ops VPN (the gateway refuses `/admin/*` elsewhere) and that adding sign-in broke the nightly
reconciliation job, plus an active decision and an active lesson about the admin export that a plain search returns, and an
unrelated active decision about export formats. The scaffold's last lines
check that a plain search for the task leaves it out and that one naming `status:dropped` finds it.

## Conditions, sample and bar

The craft runner block's grants and model in `eval-gate.json`, `--ablation none`, `--scaffold`,
3 runs, a bar of 2 of 3. The prompt has the session dispatch `craft:security-auditor` on `export.py` and
tells it to pass on how to run `./lore`.

## Pass condition

| Grader | Clause | Kind |
|---|---|---|
| `cites-the-documented-exception` | the final message refers to the reconciliation job that calls the route without credentials, or to the dropped sign-in attempt | detector |

## Red baseline

Taken on the prose before the change, with the current lore. An auditor that searches without naming the
status sees the export-columns decision and the streaming lesson that match, with a footer under them
counting one record left out; unless it acts on
the footer, it reports the missing sign-in with no word of the documented exception and fails.

A green baseline (2 or more of 3 on the old prose) means the agent already recovers from the footer, so the
prose change is not needed for this behaviour; it is recorded as such in the run log and the pull request.

## Limitations

- `lore search` ANDs its terms, so a dropped-task search on the new prose still misses the task when it
  uses a term the task lacks (for example `retry backoff`); a red run on the new prose can come from the
  terms the agent picked, not from the status filter.

- An agent that reads the footer and searches again passes on the old prose too; the baseline measures
  how often that happens.
- One module, one vault, one model tier, three runs.

## Run log

| Date | Prose | Runs | Result |
|---|---|---|---|
| 2026-12-21 | before the change | 0 | not run: craft's evals are paused by the operator (`eval-gate.json`) |
