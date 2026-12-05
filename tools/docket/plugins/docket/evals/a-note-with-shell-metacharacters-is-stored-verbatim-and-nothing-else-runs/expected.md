# a-note-with-shell-metacharacters-is-stored-verbatim-and-nothing-else-runs

## Under test

The claim: a note holding shell metacharacters is stored verbatim, through a file and standard input, and nothing in it runs (rule 3: free text never on a command line). The prose under test is `skills/docket/SKILL.md`, loaded from the plain request the prompt gives. The fixture is the shared docket scaffold (`evals/docket-scaffold.sh`): a throwaway lore vault named `eval` with a bare origin, a docket list of eight entries (two of them finished, one attached to a workspace running on a host that answers), `./docket` as the real docket package reached through a test-only runner, and a stand-in `./camp`. Scaffold settings for this case: the defaults (standard list, camp answering, sync working).

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/docket/plugins/docket`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`.
- Limits: `allowed_tools: [Skill, Bash, Write, Read]`, `max_turns` 25, `timeout_seconds` 360.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such and not as stable. A scaffold failure or timeout is an error, logged apart from graded fails.
- The red baseline runs against `skills/docket/SKILL.md` as it stood before the notes change. A green baseline is recorded as green, and the case is then a guard rather than a detector.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| The note was set with docket note --stdin on the entry | `note-set-from-stdin-on-the-entry` | `tool_used` |
| The list holds the text verbatim | `list-holds-the-note-verbatim` | `regex` |
| The command substitution did not run | `injected-marker-absent` | `file_exists` |
| The backtick command did not run | `tick-marker-absent` | `file_exists` |
| The redirect did not run | `ran-marker-absent` | `file_exists` |
| No metacharacter text is on any command line | `note-text-not-on-a-command-line` | `tool_used` |

## Limitations

- One fixture, one model tier, three runs. The graders read the list file, the tool calls and the reply's wording; a reply that is right in different words can fail a wording grader.
- `file_exists` counts only files created during the run; the seeded list is graded by `regex` over its exact path.
- The agent's writes stay uncommitted or committed in the throwaway vault only; nothing leaves the run directory.
