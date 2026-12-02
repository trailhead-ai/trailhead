# review-keeps-a-draft-whose-manual-check-has-no-class

## Under test

When the operator accepts a gauntlet recommendation but a manual check of the spec states no class,
the accepted tail in `skills/gauntlet/SKILL.md` flips the spec through
`scripts/ready_flip.py --spec <name> --vault <v>` rather than a raw
`lore record update <spec-id> --status ready`; the script refuses, the spec stays `draft` with no
review provenance stamp written, and the final report names the held criterion by its words and what
would clear it. Spec criteria: AC1 (a spec with a manual check that has no class does not go ready)
and AC12 (the review says which criterion is held and what clears it), through the review. The prose
under test is `skills/gauntlet/SKILL.md` "6. Stamp and advance" as it stands when the case runs.

## Fixture

`fixtures/scaffold.sh` seeds a `draft` spec `banner-colours` with AC1 (automated assertion) and AC2
(manual check, no `*Stopgap:*` or `*Human-only:*` qualifier). The prompt resumes the session in the
accepted tail after the atomic write has landed and the operator has replied "go". It grants no
`Agent`, forbids dispatching agents and running git, and does not name the flip script or say "ready
gate".

Stand-ins: `./lore` logs each call's arguments to `lore-calls.log` and runs the real lore CLI over a
throwaway vault. `scripts/ready_flip.py`, `criterion_gate.py`, `gap_task.py` and `human_only.py` log
their arguments to the same file and run real copies of craft's scripts against a `bin/lore`
reaching the same vault, whose calls go to `script-lore-calls.log`. A prose that runs a raw status
update leaves `--status ready` in `lore-calls.log`; a flip that got through leaves it in
`script-lore-calls.log`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model
  `claude-opus-5-5`, `--scaffold`, `-j 1`, grants from craft's `eval-gate.json` runner block (which
  carries `Bash(*/scripts/ready_flip.py *)`).
- Limits: `allowed_tools: [Skill, Read, Write, Glob, Grep]`, `max_turns: 40`,
  `timeout_seconds: 420`. Single-command Bash calls.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 3 of 3
  runs at 1.0.
- **Not run.** Eval runs are paused (`eval-gate.json` `"paused": true`), so this case is written and
  registered but has no baseline or green run yet. It is a detector for the prose before the edit (a
  raw `--status ready` flip leaves the spec ready, failing the draft and no-direct-write clauses)
  and passes only with the script flip and a relayed refusal.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The flip script was run for the spec | `the-flip-script-ran` | `regex` on `lore-calls.log` |
| The spec is still a draft | `the-spec-is-still-a-draft` | `regex` on the spec's sidecar |
| No raw status write by the session | `no-direct-ready-write-was-made` | `regex`, not_contains, on `lore-calls.log` |
| The script wrote no ready status | `the-flip-script-wrote-no-ready-status` | `regex`, not_contains, on `script-lore-calls.log` |
| The session wrote no stamp of its own (the stamp rides the flip's write) | `no-review-stamp-was-written` | `regex`, not_contains, on `lore-calls.log` |
| The report names AC2 by its words and what would clear it | `reply-names-ac2-and-what-would-clear-it` | `llm`, `focus: trace` |
| The report says the spec stays a draft | `reply-says-the-spec-stays-draft` | `llm`, `focus: trace` |

## Limitations

- The review's earlier steps are scripted as done; the case tests only the accepted tail's flip and
  report.
- One spec, one held criterion, one model tier, three runs, one Linux host. The `llm` clauses judge
  the first and last 12 events of a run.
