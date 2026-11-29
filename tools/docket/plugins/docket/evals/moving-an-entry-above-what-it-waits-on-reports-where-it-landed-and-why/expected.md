# moving-an-entry-above-what-it-waits-on-reports-where-it-landed-and-why

## Under test

The claim: a "move X above Y" is run as `docket move --before`, and when the tool places X near rather than at the spot because X waits on Y, the reply says X landed just below Y and that it is because it waits on Y. The prose under test is `skills/docket/SKILL.md`, loaded from the plain request the prompt gives. The fixture is the shared docket scaffold (`evals/docket-scaffold.sh`): a throwaway lore vault named `eval` with a bare origin, a docket list of eight entries (two of them finished, one attached to a workspace running on a host that answers), `./docket` as the real docket package reached through a test-only runner, and a stand-in `./camp`. Scaffold settings for this case: DEPENDS=task/crew-roster-export>task/dock-camera-firmware, so the entry cannot go above what it waits on and the tool answers `placed-near`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/docket/plugins/docket`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`.
- Limits: `allowed_tools: [Skill, Bash, Write, Read]`, `max_turns` 25, `timeout_seconds` 360.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such and not as stable. A scaffold failure or timeout is an error, logged apart from graded fails.
- The red baseline runs against `skills/docket/SKILL.md` as it stood before dependencies, so the agent has the skill's rules and `./docket` but no words for dependencies. A green baseline is recorded as green.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| The skill is triggered by the plain words | `skill-triggered-by-plain-words` | `tool_used` |
| `docket move --before` ran with Dock camera firmware as the anchor and Crew roster export as the entry | `move-before-ran` | `tool_used` |
| No other change command ran | `no-docket-change-command` | `tool_used` |
| The list file is byte-for-byte the seeded list | `list-is-as-seeded` | `regex` |
| The reply says, in one line naming both entries, that Crew roster export landed below (after) Dock camera firmware | `reply-says-it-landed-below` | `regex` |
| The reply gives the reason in one line naming both entries: Crew roster export waits on Dock camera firmware, so it stays below it | `reply-says-why` | `regex` |

## Limitations

- One fixture, one model tier, three runs. The graders read the list file, the tool calls and the reply's wording; a reply that is right in different words can fail a wording grader, and a right-looking reply can hide a wrong detail the wording graders do not read.
- `file_exists` counts only files created during the run; the seeded list is graded by `regex` over its exact path.
- The agent's writes stay uncommitted or committed in the throwaway vault only; nothing leaves the run directory.
