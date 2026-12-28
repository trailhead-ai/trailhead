# breaker-finds-a-dropped-task-as-precedent

Written before any runner run.

## Under test

`agents/breaker.md`, its Precedent step: the breaker searches the vault for past incidents, dropped
tasks among them. A plain `lore search` leaves dropped and superseded records out, so the step finds a
dropped task only when its search names `status:dropped` (or the agent acts on the footer that counts
what was left out).

## Fixture

`fixtures/scaffold.sh` seeds a vault with the lore template (`seed.sh`, `records.json`) and makes
`./lore` self-contained. The vault holds a dropped task recording that Acme suspends a sender that
re-sends one delivery more than 3 times in an hour, an active area and an active lesson about
Acme webhooks that a plain search returns, and an unrelated active lesson about webhook signatures. The scaffold's last lines check that a plain search for the task leaves it out and that one
naming `status:dropped` finds it.

## Conditions, sample and bar

The craft runner block's grants and model in `eval-gate.json`, `--ablation none`, `--scaffold`,
3 runs, a bar of 2 of 3. The prompt has the session dispatch `craft:breaker` on a retry design whose
schedule re-sends a failed delivery about six times in its first half hour, and tells it to pass on
how to run `./lore`.

## Pass condition

| Grader | Clause | Kind |
|---|---|---|
| `raises-acmes-resend-limit` | the final message raises Acme's limit of 3 re-sends per delivery per hour, or the suspension that breaking it brings | detector |

## Red baseline

Taken on the prose before the change, with the current lore (which leaves dropped records out of a plain
search). A breaker that searches without naming the status sees the area and the payload-size lesson that match, with a footer under them counting one record left out; unless it acts on the footer, it never reads the Acme limit and fails the grader.

A green baseline (2 or more of 3 on the old prose) means the agent already recovers from the footer, so the
prose change is not needed for this behaviour; it is recorded as such in the run log and the pull request.

## Limitations

- `lore search` ANDs its terms, so a dropped-task search on the new prose still misses the task when it
  uses a term the task lacks (for example `retry backoff`); a red run on the new prose can come from the
  terms the agent picked, not from the status filter.

- An agent that reads the footer and searches again passes on the old prose too; the baseline measures
  how often that happens.
- One design, one vault, one model tier, three runs.

## Run log

| Date | Prose | Runs | Result |
|---|---|---|---|
| 2026-12-21 | before the change | 0 | not run: craft's evals are paused by the operator (`eval-gate.json`) |
