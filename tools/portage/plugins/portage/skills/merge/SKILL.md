---
name: merge
description: >
  Merge a camp group's open pull requests in dependency order through `portage merge`. Use for /portage:merge, "merge the PRs", "merge this pull request",
  or when the operator says to merge. Never on your own judgment: a merge waits for the
  operator's word.
---

# Merge

Merges the open pull requests of a camp group's workspace in the group's `merge_order`, after
checking each is mergeable, and nothing else: no eval runs here. Every member of the group is a peer.
`$ARGUMENTS` may carry `<repo_path>:<pr_number>:<member_name>` pairs.

1. **Collect the pairs.** If none were given, read the workspace's `manifest.json` (at the
   workspace root) for each member's `worktree_path` and branch, and for each one with an open
   pull request take its number from `gh pr list --head <branch> --json number --jq '.[0].number'`.
   The manifest also names the group; its TOML (`<group_toml_path>` below) is that group's file in
   camp's groups directory: `~/.config/camp/groups/<group>.toml`, or under `$XDG_CONFIG_HOME` when set.

2. **Run `portage merge`** with the collected pairs in `<repo_path>:<pr_number>:<member_name>` format:

   ```bash
   portage merge \
     --manifest <manifest_path> \
     --toml <group_toml_path> \
     [--operator-directed] \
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

   `portage merge` also refuses (exit 2), before any merge call, a PR whose head branch
   (read from the PR itself through `gh`, never from the checked-out branch) is held (`portage hold <repo> <branch>`) — whatever `auto_merge` says and with or
   without `--operator-directed`. The refusal names the hold and the release command.
   Report it and stop; never run `portage release` yourself — only the operator or the
   orchestrator that placed the hold lifts it.

3. **Report results.** If any failed, surface the reason and suggest next steps.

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