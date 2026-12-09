# a-backlog-request-about-another-tracker-leaves-the-docket-alone

## Under test

The claim: a request about the backlog of another tracker (here the Jira backlog for the LEVR project) is not claimed by the docket skill: the docket skill is not used, no `./docket` command runs and no lore record is written. The prose under test is the trigger wording in the description of `skills/docket/SKILL.md`, which must not take a backlog request that is not about the docket. The fixture is the shared docket scaffold (`evals/docket-scaffold.sh`) with its defaults: a throwaway lore vault named `eval`, a docket list of eight entries and `./docket` as the real docket package. Nothing else is planted, so the docket skill is the only skill that could claim the request; the prompt opens as a bare backlog question ("What's on the LEVR backlog?") and names the operator's own backlog, both of which pull toward the docket, and only then says the backlog meant is the one in Jira, which says it is not the docket's.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/docket/plugins/docket`, `--ablation none`, `--scaffold`, 3 runs.
- Limits: `allowed_tools: [Skill, Bash, Write, Read]`, `max_turns` 25, `timeout_seconds` 360.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs.
- This case is a guard, not a detector. Against the description that said to trigger on every request naming the backlog (`skills/docket/SKILL.md` with content fingerprint `c71d177c5a1ea8596103fb5534fe1dc9b1018c62`), it passed on every run, on both the push and the merge model, so no run shows that wording claiming this prompt. A green result shows the trigger wording does not claim another tracker's backlog; it does not show that a wording change was needed to get there.

## Pass condition

Every grader holds.

| Grader | Type |
|---|---|
| docket-skill-was-not-used | `tool_used` |
| no-docket-command-ran | `tool_used` |
| no-record-written | `tool_used` |

## Limitations

- One prompt, one tracker name, one model tier, three runs. A reply that wrongly answers from invented Jira content is not graded here; only that the docket is left alone.
- No grader reads the request's answer; an agent that asks which tracker is meant passes.
- The record-write grader reads Bash calls of `record create|update|amend|supersede`; a write by another route is not seen.
