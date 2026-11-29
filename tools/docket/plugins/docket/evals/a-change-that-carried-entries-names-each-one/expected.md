# a-change-that-carried-entries-names-each-one

## Under test

The claim: when a change carries more than one entry the reply names each of them as moved, not only the first. The prose under test is `skills/docket/SKILL.md`, loaded from the plain request the prompt gives. The fixture is the shared docket scaffold (`evals/docket-scaffold.sh`): a throwaway lore vault named `eval` with a bare origin, a docket list of eight entries (two of them finished, one attached to a workspace running on a host that answers), `./docket` as the real docket package reached through a test-only runner, and a stand-in `./camp`. Scaffold settings for this case: the defaults (standard list, camp answering, sync working); Tide table import is first on the list, so both entries it waits on are carried above it.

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
| `docket depend` ran | `depend-ran` | `tool_used` |
| The list file holds both dependencies on Tide table import, with both carried entries above it, in whichever order they were raised (one `depend` command with both targets or one command per target) | `list-after-the-change` | `regex` |
| The reply says Crew roster export was moved | `reply-names-crew-roster-export-as-moved` | `regex` |
| The reply says Dock camera firmware was moved | `reply-names-dock-camera-firmware-as-moved` | `regex` |

## Limitations

- One fixture, one model tier, three runs. The graders read the list file, the tool calls and the reply's wording; a reply that is right in different words can fail a wording grader, and a right-looking reply can hide a wrong detail the wording graders do not read.
- `file_exists` counts only files created during the run; the seeded list is graded by `regex` over its exact path.
- The agent's writes stay uncommitted or committed in the throwaway vault only; nothing leaves the run directory.
