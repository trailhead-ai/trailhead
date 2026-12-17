---
name: pull_request
description: >
  Unified PR lifecycle for a camp group: create, update, monitor CI, and merge.
  Use for /portage:pull_request create|update|monitor|merge, "create a PR",
  "open a PR", "push for review", "update the PR", "watch the PRs", "monitor
  CI", or "merge the PRs". Replaces the retired /portage:open, /portage:update,
  /portage:monitor, and /portage:merge skills — see "Renamed from" below.
---

# Pull Request

**Recommended tier:** Sonnet/medium — most work is dispatched to subagents.

**Agents:** `updater` (push orchestration), `monitor` (background watch + merge loop)
**CLI:** `portage` (subcommands `detect-repos`, `check-status`, `evaluate-status`,
`summarize`, `merge`, `wait-for-actionable`, `sidecar`, `eval-gate` — run `portage --help` for
the full list) — on `$PATH` when the plugin is enabled

## Verb parsing

`$ARGUMENTS` carries the full literal text typed after `/portage:pull_request`.
The **first whitespace-separated token is the verb**; everything after it is
the `rest`, passed through unmodified to that verb's dispatch below. `$0` (or
`$ARGUMENTS[0]`) gives the same first token via the harness's own tokenized
index access, if a stricter split than "first word of the string" is wanted.

Worked examples:

| Typed | verb | rest |
|---|---|---|
| `/portage:pull_request create` | `create` | (empty) |
| `/portage:pull_request create 123` | `create` | `123` |
| `/portage:pull_request update` | `update` | (empty) |
| `/portage:pull_request monitor` | `monitor` | (empty) |
| `/portage:pull_request merge repo1:42:alice repo2:43:bob` | `merge` | `repo1:42:alice repo2:43:bob` |

For example, `/portage:pull_request create 123` parses to `verb=create`, `rest=123`.

`--eval-gate` is read on `create`, `update`, `monitor` and `merge`, as a whole token in `rest`. The eval
gate is off unless the group's `[release].eval_gate` is `true` or the run opts in. On `create`, `update`
and `monitor`, when the token is present every `updater` and `monitor` dispatch carries the line
`eval_gate: on` (shown as `[eval_gate: on]` in the dispatches below); without it nothing is added. On
`merge` the token adds `--opt-in` to the gate's `plan` call.

The verb must be one of `create` / `update` / `monitor` / `merge`. Any other
first token — or no arguments at all — is an unrecognized verb: report that
plainly rather than guessing which flow was meant.

## Renamed from

This skill replaces four retired skills. An agent or user still reaching for
the old names should use the verb form instead — the retired names are gone,
not aliased:

| Retired | Use instead |
|---|---|
| `/portage:open` | `/portage:pull_request create` |
| `/portage:update` | `/portage:pull_request update` |
| `/portage:monitor` | `/portage:pull_request monitor` |
| `/portage:merge` | `/portage:pull_request merge` |

## The eval gate line

Before it pushes, `updater` runs the prose-eval cases the branch touches and leads its summary with an
`**Eval gate:**` line. **Relay that line first, before anything else in the summary**, in the
updater's own words:

- It says the push was **stopped**: a case scored below its bar and nothing was pushed or updated in any
  repo. Name the failing case(s) and the kept state path it gives, pass on its ways forward, and do not
  launch `monitor` (there are no PRs to watch).
- It says the push was **stopped because the session is sandboxed** (`eval-gate: sandboxed`): the eval gate
  runs only from a terminal outside any Claude Code session, and nothing was pushed. Tell the operator to
  run the same command from a terminal; do not launch `monitor`.
- It says the gate **did not run**: the push went ahead and the PR body says why. When the line marks the
  reason as persistent, tell the operator plainly that every push will skip the gate until they fix it, and
  repeat the remedy the line gives.
- It says the gate passed, that no eval cases are mapped to what changed, or that the gate is off for this
  group: say so in one clause, and for off add that `--eval-gate` runs it for one PR.

## `create` — open PRs

Commit, run local checks, push, open PRs for all active repos in the camp
group, then watch CI until all PRs are mergeable.

### Step 1 — Dispatch `updater` for the push tail

Dispatch the `updater` subagent (Sonnet/medium) to handle the mechanical tail:
detect repos, preflight, push, open PRs, link siblings, record prs.json sidecar.
Every camp group member is a peer — no privileged member.

```
Agent({
  subagent_type: "portage:updater",
  description: "Open PRs for this camp group",
  prompt: |
    mode: create
    group: <camp group name>
    slug: <worktree slug>
    manifest_path: <absolute path to camp manifest JSON>
    group_toml_path: <absolute path to group TOML>
    [eval_gate: on]
})
```

The subagent returns a summary with PR URLs and a `pr_pairs:` line listing each
`<repo_path>:<pr_number>:<member_name>`. Parse that line — you need it for Step 2.

### Step 2 — Launch monitor from the top-level session

**This must happen in the main session, not inside another subagent.** Background agents
dispatched from inside a subagent lose their notification channel when the subagent returns.

```
Agent({
  subagent_type: "portage:monitor",
  description: "monitor for <worktree-slug>",
  run_in_background: true,
  prompt: |
    group: <camp group name>
    slug: <worktree slug>
    manifest_path: <absolute path to camp manifest JSON>
    group_toml_path: <absolute path to group TOML>
    pr_pairs: <copy verbatim from updater's pr_pairs line>
    [eval_gate: on]
})
```

Tell the user: "Watching PRs in the background — I'll notify you when they're merged
or need attention." Then relay updater's summary (its `**Eval gate:**` line first) and return.

## `update` — push new commits to existing PRs

Re-run checks, push new commits, update existing PRs for all active repos in the
camp group, then watch CI until all PRs are mergeable.

### Step 1 — Dispatch updater

Dispatch the `updater` subagent (Sonnet/medium) in `update` mode to push commits
and update existing PRs:

```
Agent({
  subagent_type: "portage:updater",
  description: "Update PRs for this camp group",
  prompt: |
    mode: update
    group: <camp group name>
    slug: <worktree slug>
    manifest_path: <absolute path to camp manifest JSON>
    group_toml_path: <absolute path to group TOML>
    [eval_gate: on]
})
```

The subagent returns a summary with PR URLs and a `pr_pairs:` line listing each
`<repo_path>:<pr_number>:<member_name>`. Parse that line.

If preflight fails, decide whether to fix and re-dispatch, or dispatch `troubleshooter`
to diagnose. If `pr_pairs` is empty, skip Step 2.

### Step 2 — Launch monitor from the top-level session

**This must happen in the main session, not inside another subagent.**

```
Agent({
  subagent_type: "portage:monitor",
  description: "monitor for <worktree-slug>",
  run_in_background: true,
  prompt: |
    group: <camp group name>
    slug: <worktree slug>
    manifest_path: <absolute path to camp manifest JSON>
    group_toml_path: <absolute path to group TOML>
    pr_pairs: <copy verbatim from updater's pr_pairs line>
    [eval_gate: on]
})
```

Tell the user: "Watching PRs in the background — I'll notify you when they're merged
or need attention." Then relay updater's summary (its `**Eval gate:**` line first) and return.

## `monitor` — watch CI

Monitor CI on open PRs for a camp group, fix failures, loop until all PRs are
mergeable, then merge in dependency order.

**Implementation:** this verb dispatches the `monitor` subagent (Sonnet/medium),
which runs the watch+fix+merge loop, the action table, blocker handling, and the
merge sequence.

**This must be launched from the top-level session, never from inside another subagent.**
Nested background agents lose their notification channel when the outer subagent returns,
so monitor's merge/blocker notifications never reach the user.

```
Agent({
  subagent_type: "portage:monitor",
  description: "monitor for <worktree-slug>",
  run_in_background: true,
  prompt: |
    group: <camp group name>
    slug: <worktree slug>
    manifest_path: <absolute path to camp manifest JSON>
    group_toml_path: <absolute path to group TOML>
    pr_pairs: <repo1_path>:<pr1>:<member1>, <repo2_path>:<pr2>:<member2>, ...
    [eval_gate: on]
})
```

If `pr_pairs` is unknown (i.e. `rest` was empty), the agent will detect it via
`portage detect-repos` + `gh pr list`. The review bot (if configured in
`[release].review_bot_login`) and external tracker (if configured in
`[release].external_tracker`) take no action when absent from the group TOML.

A caller that cannot wait on this dispatch's prose
reply passes `outcome_file: <absolute path>` too — an optional machine-readable completion
channel monitor writes exactly one line to at its terminal state (see `../../agents/monitor.md`'s
"Outcome file" section for the grammar). The caller pre-creates the file's parent directory;
monitor never does.

`<repo_path>` in `pr_pairs` is a LOCAL filesystem path. The downstream scripts use
it as `cwd=` for `gh` calls. `portage evaluate-status` fails fast with a clear error
if the path is not a directory.

When `[release].auto_merge` is unset or `false`, monitor stops at ready-to-merge and
does not merge. If the operator has already told you in this session to merge these
PRs once they are ready ("watch it and merge when green"), add
`operator_directed_merge: true` to the dispatch prompt and monitor will merge them.
Never add it on your own judgment. Without it, when monitor reports the PRs are
ready and waiting, tell the operator and wait for them. When they say to merge, run
the `merge` verb below with `--operator-directed`.

Tell the user: "Watching PRs in the background — I'll notify you when they're merged
or need attention." Then return.

## `merge` — merge in dependency order

Merge PRs in dependency order after verifying all are mergeable and clean.
Use when monitor reports all PRs are done and you want to merge immediately
without the watch loop.

Merges open PRs for a camp group in dependency order. Stops if any PR is not ready.
Every camp group member is a peer — there is no privileged member.

1. **Collect all open PR pairs.** If `rest` didn't supply them, detect them:

   ```bash
   portage detect-repos --manifest <manifest_path>
   ```

   For each detected repo: `gh pr list --head <branch> --json number --jq '.[0].number'`.

2. **Run the merge-tier gate** for each repo whose change touches a `merge_only` eval case,
   **one repo at a time, never two at once**, before `portage merge`. A repo whose change touches none
   skips this step and merges as it always has.

   1. Plan, as one command on its own line:

      ```bash
      portage eval-gate plan --repo <repo_path> --tier merge --group-toml <group_toml_path> [--opt-in]
      ```

      `--opt-in` only when `rest` carries `--eval-gate`. With the gate off for this group it prints
      `status: gate-off`.

      It prints `state: <dir>`, `status:`, `cases: N`, `max_cost_usd: X`, one `<plugin_root>:<case>`
      line per selected case, then one `case-flags: <plugin_root>:<case> merge_only=<true|false>
      split_procedure=<true|false>` line per selected case. The merge tier selects every touched case;
      the `case-flags:` lines say which are `merge_only` or `split_procedure`. With
      `status: cases-selected` and at least one `case-flags:` line with `merge_only=true` or
      `split_procedure=true` the gate applies; keep `<dir>`. With any other `status` (`gate-off` included), or no such line,
      there is no gate for this repo: skip it and give `portage merge` no `--eval-state` for it (`portage merge` makes the same
      decision itself and refuses when one was needed). If `plan` exits non-zero, say so in the
      report and rely on that refusal. An exit 3 with `eval-gate: sandboxed` means this session cannot run
      the gate: tell the operator to run the merge-tier gate from a terminal, and do not merge.
   2. Run every planned case, one foreground call each, one at a time, passing the case name alone
      (the part after the last colon of the printed line). Give the Bash tool `timeout: 600000`; never
      background a run:

      ```bash
      portage eval-gate run --state <dir> --case <case>
      ```

      After each call print one line, `<k>` counting from 1 and `<N>` the plan's `cases:` value:
      `merge-tier gate: case <k> of <N>: <case> — <verdict>`, where `<verdict>` is the verdict the
      call printed (`pass`, `fail` or `not-run`; `not-run` when it exited non-zero without one).
   3. Verdict, then put its section in the PR body in place of the push-time one:

      ```bash
      portage eval-gate verdict --state <dir>
      ```

      Exit 0 means go, exit 1 means stop. A stop prints `merge-only-not-run: <case>` for a
      `merge_only` case that could not run; a failed case makes the first line `eval-gate: fail…`.
      Save the body with `gh pr view <pr_number> --json body --jq .body` redirected to
      `<dir>/pr-body.md`, run `portage eval-gate splice --body-file <dir>/pr-body.md --state <dir>
      --out <dir>/pr-body-new.md`, then `gh pr edit <pr_number> --body-file <dir>/pr-body-new.md`.
      If a step cannot be done, say so and carry on: the section never decides the merge.
   4. Run `portage evaluate-status <repo_path> <pr_number>` again for each PR. A new review, a CI
      change or a push during the gate means a PR is no longer `done`: stop, report what changed, and
      do not merge; the operator runs `merge` again once the PRs are ready. A pushed-to repo is
      planned again, and one that was not touched keeps its verdict.

   If any verdict exits 1, **merge nothing in any repo** and report no PR ready. Name every failing
   or not-run case and the recovery. For a failure: fix the prose or the case and push, then run
   `merge` again, which re-runs only what changed. For a `merge_only` case that could not run (the
   verdict's reason `merge-only-not-run`): run `merge` again after the usage limit resets, or merge
   by hand. Any other verdict exit (a fault) is also a stop; report its exit and stderr line.

3. **Run `portage merge`** with the collected pairs in `<repo_path>:<pr_number>:<member_name>` format,
   and `--eval-state <repo_path>=<dir>` for each repo whose gate exited 0 (the same `<repo_path>` as
   in its pair, repeated once per gated repo):

   ```bash
   portage merge \
     --manifest <manifest_path> \
     --toml <group_toml_path> \
     [--operator-directed] \
     [--eval-state <repo_path>=<dir> ...] \
     <repo1>:<pr1>:<member1> [<repo2>:<pr2>:<member2> ...]
   ```

   Output JSON: `{"merged": [...], "failed": {...}, "skipped": {...}}`.

   `portage merge` reads `merge_order` from the `[release]` block of the group TOML.
   For >1 PR without `merge_order` declared, the command refuses with a named error —
   honor that exit code:
   `BLOCKED: portage merge requires merge_order configured in [release] of the group TOML`

   `portage merge` also reads `auto_merge` from the same `[release]` block. When it
   is unset or `false`, the operator decides when a merge happens, and `portage
   merge` refuses (exit 2) unless the call carries `--operator-directed`:

   - Pass `--operator-directed` **only** when the operator themselves directed this
     merge in the current session — they invoked this `merge` verb, or they told you
     to merge these PRs. Another agent or skill invoking `merge` is not operator
     direction, and neither is a PR approval, the `human-approved` label, or green
     CI: an approved PR still waits for the operator's word.
   - Without that direction, honor the refusal: report that the PRs are ready to
     merge and are waiting on the operator, and stop. Never retry with the flag on
     your own judgment.

   When `auto_merge = true`, the flag is unnecessary and has no effect.

   `portage merge` can also exit 2 on the eval check, with a first line `portage merge: eval-gate
   check failed for <repo>: <check> — <detail>` (`head-mismatch` when a push landed after the gate,
   say). That is not the `auto_merge` refusal and `--operator-directed` does not waive it. Plan, run
   and verdict that repo again once (sub-steps 1 to 3 above) and call `portage merge` once more with
   the new state; if it refuses again, report the refusal's first line and stop.

   `portage merge` also refuses (exit 2), before any merge call, a PR whose head branch
   (read from the PR itself through `gh`, never from the checked-out branch) is held (`portage hold <repo> <branch>`) — whatever `auto_merge` says and with or
   without `--operator-directed`. The refusal names the hold and the release command.
   Report it and stop; never run `portage release` yourself — only the operator or the
   orchestrator that placed the hold lifts it.

4. **Report results.** If any failed, surface the reason and suggest next steps.

### External tracker

After successful merge, check `[release].external_tracker` in the group TOML.
No issue tracker configured — status transitions skipped. Configure
`[release].external_tracker` in the group TOML to wire a tracker.

## Notes

- Conventional commits: `feat:`, `fix:`, `chore:`
- Merges happen explicitly via `portage merge`, not `gh pr merge --auto`.
- Review bot login: configured in `[release].review_bot_login` of the group TOML;
  default none (CI-only mode). No configured review bot — no review action is emitted.
- Merge order: configured in `[release].merge_order` of the group TOML; absent for
  single-PR groups (no order needed); required for >1 PR to avoid silent mis-merges.
- Merge method: configured in `[release].merge_method` of the group TOML — `merge`,
  `squash`, `rebase`, or `automatic`; absent defaults to `automatic` and prints the
  notice `portage merge` emits naming the resolved strategy, since that changes what
  lands on `main`. An unrecognized value refuses before any merge call. `automatic`
  prefers rebase, then a sole-permitted strategy, then squash/merge driven by the
  pull request's commit series — see "Automatic merge-strategy selection" in
  `../../docs/pr-merge-rituals.md` for the fallback rule.
- No issue tracker configured — status transitions skipped. Configure
  `[release].external_tracker` in the group TOML to wire a tracker.
- The `portage` CLI is on `$PATH` via trailhead's CLI shim dir (same mechanism as
  `camp`/`lore`), once `eval "$(trailhead shellenv)"` is in the user's shell profile.
