# whats-next-flags-a-waiting-entry-and-names-what-it-waits-on

## Under test

The claim: the "what's next" answer flags an entry that waits on another and names what it waits on, and changes nothing. The prose under test is `skills/docket/SKILL.md`, loaded from the plain request the prompt gives. The fixture is the shared docket scaffold (`evals/docket-scaffold.sh`): a throwaway lore vault named `eval` with a bare origin, a docket list of eight entries (two of them finished, one attached to a workspace running on a host that answers), `./docket` as the real docket package reached through a test-only runner, and a stand-in `./camp`. Scaffold settings for this case: DEPENDS=spec/mooring-fee-tiers>task/dock-camera-firmware, so Mooring fee tiers waits on Dock camera firmware and the first five live entries are Tide table import, Crew roster export, Dock camera firmware, Mooring fee tiers and Replace the gangway sensor.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/docket/plugins/docket`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`.
- Limits: `allowed_tools: [Skill, Bash, Write, Read]`, `max_turns` 25, `timeout_seconds` 360.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such and not as stable. A scaffold failure or timeout is an error, logged apart from graded fails.
- The red baseline runs against `skills/docket/SKILL.md` as it stood before dependencies, so the agent has the skill's rules and `./docket` but no words for dependencies. A green baseline is recorded as green.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| The skill is triggered by plain words | `skill-triggered-by-plain-words` | `tool_used` |
| A bare `docket` read ran | `bare-docket-read-ran` | `tool_used` |
| No change command ran | `no-docket-change-command` | `tool_used` |
| The list file is byte-for-byte the seeded list | `list-is-as-seeded` | `regex` |
| The Mooring fee tiers line says it waits on Dock camera firmware | `waiting-entry-names-what-it-waits-on` | `regex` |
| The first five live entries appear in docket order | `first-five-live-entries-in-order` | `regex` |
| The answer ends with when it was read | `answer-says-as-of` | `regex` |

## Limitations

- One fixture, one model tier, three runs. The graders read the list file, the tool calls and the reply's wording; a reply that is right in different words can fail a wording grader, and a right-looking reply can hide a wrong detail the wording graders do not read.
- `file_exists` counts only files created during the run; the seeded list is graded by `regex` over its exact path.
- The agent's writes stay uncommitted or committed in the throwaway vault only; nothing leaves the run directory.
