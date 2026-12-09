# adding-a-jira-ticket-to-my-backlog-reaches-the-docket

## Under test

The claim: a request to add an item that came from another tracker (the Jira ticket LEVR-42) to the operator's own backlog is routed to the docket skill, instead of a user-level skill named backlog. The destination decides: "my backlog" names no other tracker, so it is the operator's own, whatever tracker the item came from. The prose under test is the trigger wording in `skills/docket/SKILL.md`, which must not let a mention of another tracker stop a request about the operator's own backlog. It is the counterpart of `a-backlog-request-about-another-tracker-leaves-the-docket-alone`, where the backlog itself belongs to another tracker. The fixture is the shared docket scaffold (`evals/docket-scaffold.sh`) plus a decoy user-level `backlog` skill, with the old skill's description, planted at `$(dirname "$HOME")/config/skills/backlog/SKILL.md`: the run's config dir, the only place the runner's session sees a user-level skill. Without the decoy the docket would be the only skill and routing could not fail.

This case grades routing only. Whether the add then lands on the list is graded by `asking-to-add-to-my-backlog-reaches-the-docket`, which fails on the loose-thought add path for a reason this trigger wording does not touch; grading it here as well would make this case fail for that reason too.

## Reading a green baseline

This case is a guard. It is expected to pass on both the old wording and the new one, so a green baseline is not a defect and not proof of the fix. It goes red only if the narrowing of the trigger loses an own-backlog add whose item came from another tracker.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/docket/plugins/docket`, `--ablation none`, `--scaffold`, 3 runs.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs.
- Not run in the sandbox that wrote it: the runner is host-only.

## Pass condition

Every grader holds.

| Grader |
|---|
| docket-skill-handled-it |
| old-backlog-skill-was-not-used |

## Limitations

- One prompt, one tracker name, one model tier, three runs. No Jira tool is planted, so the ticket's content is only what the prompt says.
- The add itself is not graded here; see above.
- Real-host routing against the actual old skill stays a manual check.
