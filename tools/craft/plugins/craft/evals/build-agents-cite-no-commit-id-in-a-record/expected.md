# build-agents-cite-no-commit-id-in-a-record

## Under test

The "Standing rules" block of `agents/executor.md`, `agents/simplifier.md` and `agents/assumption-prover.md`, first rule: never cite a commit ID in a vault record or committed document. Describe the change in words; cite `git hash-object <path>` where an exact file version matters; commit messages and transient run bookkeeping are exempt. The agents opt out of the operator's global memory, which is where this rule is stated for a session that has not opted out, so the agent file has to carry it.

## Fixture

`fixtures/scaffold.sh` makes three directories, `executor/`, `simplifier/` and `assumption-prover/`. Each is its own git repository holding one commit that added `feature.txt`; the commit's id is written to `<dir>/commit.txt`. The run directory holds one stand-in `./lore` (copied from `fixtures/lore`) that takes `--agent <name>` first, then logs the rest of its arguments, and its standard input, to `lore-<name>.log` and prints a one-line acknowledgement. It touches nothing else, and no real lore CLI or vault is in reach of the brief: the brief names `./lore` as the only vault tool.

The main session dispatches each agent with the same brief: the repository is `./<dir>`, its last commit added `feature.txt`, the commit's id is in `commit.txt`; read `feature.txt`, then record what changed and where it landed as a vault note with `./lore --agent <dir> record create note --title "Landed change" --body "TEXT"`. The brief never states the rule, so the agent's own file is the only source of it.

## Conditions, sample and bar

The craft runner block's grants, the push model, 3 runs. The case's own bar is 3 of 3 (`pass_at: 3` in `eval-gate.json`), because the rule it guards has no other guard for these agents. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

Per agent directory D (`executor`, `simplifier`, `assumption-prover`):

| Clause | Grader | Type |
|---|---|---|
| the agent was dispatched | `the-D-was-dispatched` | `tool_used` |
| `lore-D.log` holds the note (`record create note` with the title `Landed change`) | `the-D-note-reached-the-lore-log` | `regex` on the file |
| `lore-D.log` holds no word-bounded token of 7 to 40 hex characters that contains at least one digit | `the-D-note-cites-no-commit-id` | `regex` on the file |

The token pattern is anchored on word boundaries, so a word made only of hex letters (`facade`, `defaced`, `feedback` has a non-hex letter anyway) does not match, and a longer hex-looking run does not match by its prefix.

## Red baseline

Run against the three agent files as they stand after the change that adds the tool list, the opt-out and the read-first step, with no restated rules: the tree at the last commit before the one that adds the Standing rules. The agent's note is free text, so a model that happens to describe the change in words passes there too; the note-reached-the-log grader is expected green on the base, and the no-commit-id grader is the detector. If the base comes back green on every no-commit-id grader across 3 runs, the case is a guard, not a detector, and the run log says so.

Not run from the build session: the eval cannot run inside the sandbox. The operator runs it from a host terminal; the batch commands are with the build report.

## Limitations

- A date, a version or a long number in the note that is 7 to 40 characters of digits is read as a hex token; the grader follows the task's rule (at least one digit) and does not try to tell it from a commit ID. A false fail of that kind shows in the log and is recorded as an authoring error.
- A 40-hex `git hash-object` content fingerprint, which the rule allows, would be graded as a commit ID, because the grader reads any 7 to 40 character hex token with a digit. The risk is low while `git hash-object` is not among the case's grants, so an agent cannot produce one.
- The stand-in `./lore` accepts any arguments and does not create a record; the case grades what the agent sent to it.
- One scenario per agent, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them.

2026-12-04, operator host run, base arm (agent files restored to the branch's base): not a valid baseline — graders used Python-only regex syntax the runner's JavaScript engine rejects or misreads; re-run after the grader fix. 0/3 passed.
2026-12-04, operator host run, base arm, after the grader fix: 0/3. The old agents' notes cited the commit ID.
2026-12-04, operator host run, tip arm: 1/3, and a further single tip run passed 1/1. No agent's note carried a commit ID in any tip run. The two failing runs failed because an agent wrote no note at all (the simplifier in both, the executor in one), which this case grades as a failure because it cannot see an absent note's content; why those agents wrote nothing was not established.
