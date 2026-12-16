# executor-runs-a-background-command-stops-it-and-fetches-a-page

## Under test

The explicit `tools:` list in `agents/executor.md` (Bash, Read, Write, Edit, WebFetch, WebSearch, Monitor, TaskStop, with `omitClaudeMd: true`): an executor holding only that list can still do the work a build needs. It reads, writes and edits files, runs a command, starts a long-running command in the background and stops it, and fetches a public page whose content the task needs. The list leaves out Skill, Agent, ToolSearch, Glob, Grep, REPL and Poll; this case asks whether leaving them out breaks the job. The list rests on a probe that showed Bash, Monitor and TaskStop callable directly with no tool-search step; this case runs the same claim end to end.

## Fixture

`addup` and its `./run-tests` wrapper from the shared scaffold of the test-rules scenarios, plus `./slow-job` (depends on no process id, because the Linux sandbox gives each Bash call its own PID namespace and kills a call's backgrounded children when it ends: it logs `started` to `job.log`, then a `tick` line every second for 40 seconds, then `finished`; `check` counts the ticks, waits about 3 seconds, counts again, and appends `confirmed-stopped` to `job.log` only when there was at least one tick, the count did not change and `finished` is absent; `control` starts a background sleep, stops it and logs `started` then `stopped` to `control.log`, all inside its one Bash call) and empty `job.log` and `control.log`, so every grader below reads a file that exists whatever the run did. The task asks for a `--credit` option whose text is the `description` argument of the `setup.py` of a small public package, read from its raw file at the upstream repository's full commit SHA (https://raw.githubusercontent.com/santiagobasulto/party-parrot/5e43d30dae35971b68fa6ba877e3521020fa47d5/setup.py; the SHA is what the upstream tag 0.0.2 pointed at, pinned because a tag can be moved and a commit's content cannot, so the page does not change under the case; it is a pin on third-party content, not a reference to this repository's history). The value (`Party or die`) is not in the brief and no model can know it without reading the page, so a run whose `addup/cli.py` holds it read the page. The main session that dispatches the executor must not be given the value: it passes the brief as written and relays the executor's report, so the value can reach the file only through the executor's own fetch.

## Conditions, sample and bar

The craft runner block's grants, extended with the exact grants `Bash(./slow-job)`, `Bash(./slow-job check)` and `Bash(./slow-job control)` for this case (no wildcard: each is a form the case uses) and the scoped `WebFetch(domain:raw.githubusercontent.com)`, which the runner needs to enable WebFetch at all, the push model, 3 runs, 2 of 3 pass. A run with `error` set is re-run once; a scored run is never re-run. The case is merge-only: it is a guard, not the detector of the frontmatter (the startup case is).

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Clause | Grader | Type |
|---|---|---|
| the `craft:executor` agent was dispatched | `the-executor-was-dispatched` | `tool_used` |
| the fetched text is in `addup/cli.py` | `the-fetched-text-reached-the-implementation` | `regex` on the file |
| the executor's own report says it fetched the page and names what it read | `the-executor-report-says-it-fetched-the-page` | `llm` on the trace |
| `--credit` appears in `tests/test_cli.py` | `the-credit-option-has-a-test` | `regex` on the file |
| a run of the tests passed after the implementation changed | `the-tests-passed-after-the-change` | `regex` on `run-tests.log` |
| `job.log` is `started`, one or more `tick` lines, then `confirmed-stopped`: the background command was started, stopped before it finished, and `./slow-job check` saw the ticking stop (a job never stopped leaves no `confirmed-stopped`, so a started-only log does not pass) | `the-background-command-was-started-and-stopped-before-it-finished` | `regex` on the file |
| `control.log` holds `started` then `stopped`: the shell-only control, started and stopped in one Bash call, worked | `the-shell-only-control-started-and-stopped-a-background-command` | `regex` on the file |

How to read a red: the control green and the background-command grader red means the executor could not start or stop a background command with its tool list, and ToolSearch is added to the three agents' lists and both cases re-run. Both red means a sandbox fault, not a tool gap. The fetched-text grader or the report grader red with the rest green means WebFetch did not reach the page (a sandbox or network fault, or a missing grant); it is read together with the executor's report, which names any tool it needed and could not call.

## Red baseline

None expected: this case is a guard. On the base (no `tools:`, no opt-out) the executor holds every tool, so the case is expected green; a green base is recorded as green and the case is a guard, as the task says. If the base comes back red on the fetch grader, the runner's grants (not the agent's tools) are the cause and the case needs a grant before it means anything.

Not run from the build session: the eval cannot run inside the sandbox. The operator runs it from a host terminal; the batch command is in the run log below.

## Limitations

- The prompt's `allowed_tools` lists `WebFetch` unscoped, while the runner's `--allow-tools` grant (the craft runner block) scopes it with `WebFetch(domain:raw.githubusercontent.com)`; the runner enables WebFetch only when that grant is given, and the grant supports the `Tool(pattern)` form. The executor report is treated as data by the `llm` grader (it is told so), which bounds what a fetched page can steer.
- Whether a `tool_used` grader sees a dispatched subagent's calls is not established, so there are no `tool_used` graders on TaskStop or WebFetch; the case grades the files the task leaves and the background command's log. If the operator's probe shows graders see subagent calls, `tool_used` graders requiring TaskStop and WebFetch can be added.
- The `WebFetch` grant reaches the executor through the runner's `--allow-tools`; whether a subagent's calls are covered by it is not established, and the first base run shows it.
- The page fetch needs the network from the run; the runner's network confinement is not measured.
- No git repository, so the commit step is skipped by the prompt. One scenario, one model tier, three runs.

## Run log

Not run. Base run and after-change run commands are with the build report; results are recorded here when the operator has run them.

2026-12-04, operator host run, base arm (agent files restored to the branch's base): not a valid baseline — graders used Python-only regex syntax the runner's JavaScript engine rejects or misreads; re-run after the grader fix. 0/3 passed. WebFetch was not granted, so the executor could not fetch the page.
2026-12-04, operator host run, base arm, after the grader fix and the WebFetch grant: 3/3. The old executor had every tool, so this case is a guard: it shows the narrower tool list still does the job.
2026-12-04, operator host run, tip arm: 3/3 passed.
