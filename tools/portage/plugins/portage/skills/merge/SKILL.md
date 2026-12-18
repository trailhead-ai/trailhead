---
name: merge
description: >
  Merge a camp group's open pull requests in dependency order, after the merge-tier eval gate,
  through `portage merge`. Use for /portage:merge, "merge the PRs", "merge this pull request",
  or when the operator says to merge. Never on your own judgment: a merge waits for the
  operator's word.
---

# Merge

Merges the open pull requests of a camp group's workspace in the group's `merge_order`, after
checking each is mergeable. Every member of the group is a peer. `$ARGUMENTS` may carry
`<repo_path>:<pr_number>:<member_name>` pairs and the token `--eval-gate`.

1. **Collect the pairs.** If none were given, read the workspace's `manifest.json` (at the
   workspace root) for each member's `worktree_path` and branch, and for each one with an open
   pull request take its number from `gh pr list --head <branch> --json number --jq '.[0].number'`.
   The manifest also names the group; its TOML (`<group_toml_path>` below) is that group's file in
   camp's groups directory: `~/.config/camp/groups/<group>.toml`, or under `$XDG_CONFIG_HOME` when set.

2. **Run the merge-tier gate** for each repo whose change touches a `merge_only` eval case,
   **one repo at a time, never two at once**, before `portage merge`. A repo whose change touches none
   skips this step and merges as it always has.

   1. Plan, as one command on its own line:

      ```bash
      portage eval-gate plan --repo <repo_path> --tier merge --group-toml <group_toml_path> [--opt-in]
      ```

      `--opt-in` only when `$ARGUMENTS` carries `--eval-gate`. With the gate off for this group it prints
      `status: gate-off`.

      It prints `state: <dir>`, `status:`, `cases: N`, `max_cost_usd: X`, one `<plugin_root>:<case>`
      line per selected case, then one `case-flags: <plugin_root>:<case> merge_only=<true|false>
      split_procedure=<true|false>` line per selected case. The merge tier selects every touched case;
      the `case-flags:` lines say which are `merge_only` or `split_procedure`. With
      `status: cases-selected` and at least one `case-flags:` line with `merge_only=true` or
      `split_procedure=true` the gate applies; keep `<dir>`. With any other `status` (`gate-off` included), or no such line,
      there is no gate for this repo: skip it and give `portage merge` no `--eval-state` for it (`portage merge` makes the same
      decision itself and refuses when one was needed). If `plan` exits non-zero, say so in the
      report and rely on that refusal.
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
      `merge_only` case that could not run, and `could-not-sign-in: <case>` for a case whose eval runner
      could not sign in (this session cannot run the gate); a failed case makes the first line `eval-gate: fail…`.
      Save the body with `gh pr view <pr_number> --json body --jq .body` redirected to
      `<dir>/pr-body.md`, run `portage eval-gate splice --body-file <dir>/pr-body.md --state <dir>
      --out <dir>/pr-body-new.md`, then `gh pr edit <pr_number> --body-file <dir>/pr-body-new.md`.
      If a step cannot be done, say so and carry on: the section never decides the merge.

   If any verdict exits 1, **merge nothing in any repo** and report no PR ready. Name every failing
   or not-run case and the recovery. For a failure: fix the prose or the case and push, then merge
   again, which re-runs only what changed. For a `merge_only` case that could not run (the
   verdict's reason `merge-only-not-run`): merge again after the usage limit resets, or merge by hand. For
   `could-not-sign-in`: tell the operator to run the merge-tier gate from a terminal on this host, and do not
   merge. Any other verdict exit (a fault) is also a stop; report its exit and stderr line.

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
     merge in the current session — they invoked this skill, or they told you
     to merge these PRs. Another agent or skill invoking it is not operator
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

## Notes

- Merges happen explicitly via `portage merge`, not `gh pr merge --auto`.
- Merge order: configured in `[release].merge_order` of the group TOML; absent for
  single-PR groups (no order needed); required for >1 PR to avoid silent mis-merges.
- Merge method: configured in `[release].merge_method` of the group TOML — `merge`,
  `squash`, `rebase`, or `automatic`; absent defaults to `automatic` and prints the
  notice `portage merge` emits naming the resolved strategy, since that changes what
  lands on `main`. An unrecognized value refuses before any merge call. `automatic`
  prefers rebase, then a sole-permitted strategy, then squash/merge driven by the
  pull request's commit series — see "Automatic merge-strategy selection" in
  `../../docs/pr-merge-rituals.md` for the fallback rule.
- The `portage` CLI is on `$PATH` via trailhead's CLI shim dir (same mechanism as
  `camp`/`lore`), once `eval "$(trailhead shellenv)"` is in the user's shell profile.