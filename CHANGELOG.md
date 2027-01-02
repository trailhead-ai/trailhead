# Changelog

All notable, user-visible changes to trailhead are documented here, in the
format described by [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

- `trailhead install --harness linear` sets up Linear's cloud coding agent with one command, and needs no
  Claude Code. It puts the skills and rules where the agent reads them, with the paths inside them filled in,
  puts `lore`, `portage` and `trailhead` on the PATH of the agent's shell, and sets a git identity when there is
  none. The [Linear guide](https://trailhead-ai.github.io/docs/linear.html) has the setup script to paste into Linear.
- `trailhead install --vault-repo <owner/repo> --vault-key-secret <name>` clones a team's private lore vault
  with a read-only deploy key and registers it. The key is rebuilt when its line breaks were lost, refused with
  a message when part of it is missing, never printed, and removed when the clone ends.
- The portage plugin now ships the merge-method guide its merge skill points to.
- `/portage:pickup` starts work from an issue. It reads the issue through the tracker your agent
  instructions name, stops and says who has it when it is assigned to someone else, otherwise assigns it
  to you, creates one task linked to it, and hands that task to `/craft:build`, or to
  `/craft:brainstorm` when what to build is still open. Comments that would change the work are shown to
  you, not acted on. No tracker is built in: with none named, it asks instead of guessing from where the
  code is hosted. Craft itself knows nothing about issues. An issue with no list of when it is done gets
  one first: you are shown the text, and it is added to the issue after you say yes. When your instructions say
  how an issue being worked on is shown, by a status or a label, pickup sets that too. The task has every pull
  request mention the issue without closing it, so the issue shows the work.
- `/portage:settle` closes an issue when it is done. It checks each line of the issue's own Done when
  against the project, shows you what it found, and after you say yes ticks the lines on the issue and closes
  it. When something is left, it ticks what is done, leaves the issue open and unassigns you, also after a yes.
  It looks at no task or spec, and merging a pull request changes nothing on an issue. A status or label that
  marks the issue in progress is taken off when it is closed or handed back.
- `/portage:settle` also does what your agent instructions say settling an issue involves, such as moving staged
  records into the vault or telling someone. What each step would change is in the question it asks, and when a step
  fails the issue stays as it is. Say so in the instructions when a step is also for an issue that is already closed.
  With no such instructions nothing changes. The portage README shows how to write them.
- `/portage:file` puts work you won't do now in the issue tracker. Each item goes into the open issue it belongs
  to, in its description and its Done when, or into a new issue with its own Done when, assigned to nobody. You see
  every place and the exact text first, and can change or drop any item; nothing is posted before you say yes. Credentials
  and contact details are left out. Adding work to a closed issue reopens it. With no tracker named, it tells you the
  items were not saved and saves them nowhere.
- `/portage:escort` goes with a merged pull request until main is green, then tells you. It follows the workflows your
  project's agent instructions name as having to be green on main, and nothing else; with none named it does nothing.
  `/portage:merge` ends with it, and you can run it on its own to check main's latest commit. When a later merge has
  started its own run, it follows that one. A workflow that never started is reported as not run. A failed run has its
  failed jobs rerun once. When they fail again, the escort claims the failure by creating the branch
  `fix-main/<workflow>`, so two sessions never work on the same one, and opens a pull request with a fix, or reports what
  it found and why it stopped. It never merges the fix without your word. Until the branch is gone, later failures of
  that workflow are left alone.
- `/craft:build`'s one review reads every repository's diff together. `craft:code-reviewer` also
  reports duplication, missed helpers and leftovers, in a `Simplify` section that never affects its
  verdict. Build reviews again only when a fix could have changed behaviour nobody has checked.
  A Sensitive build runs its security audit after the review's fixes instead of beside the review,
  and answers lesser findings in the pull request rather than changing code for them.
- On a host switched to cmux, `camp attach` and `camp new` from a terminal outside cmux (an ssh
  login, another terminal app) open the session in that terminal, in cmux's own text client.
  `Ctrl-b d` leaves it and keeps the session running. They previously said to open it from the app.
  camp also finds a cmux server whose socket is in another runtime directory than this shell's.
- `lore sync` now updates a read-only vault that is its own git repository with an `origin` remote:
  it fetches and resets the vault to the remote branch, with or without `--pull-only` or `--vault`.
  Commits and edits to tracked files made in that folder are discarded, and the output says so and
  names the last commit dropped. Untracked files are never overwritten: sync stops and names any that
  are in the way. Nothing is committed or pushed. A read-only vault with no `origin` is still
  skipped, or refused when named; one on a detached HEAD, mid-rebase or holding a submodule fails
  the sync.
- `lore sync`, `lore publish` and `lore resolve` run from a git hook or alias act on the vault, not on
  the repository the hook belongs to. `lore sync` could previously commit and push to that repository.
- On a host switched to cmux, `camp stop` is refused from inside any of the session's own terminals,
  through tmux too, also when the cmux environment variable is missing or stale. Running a stop again
  after some terminals did not end tries those terminals again. `camp remove` run from inside its own
  session exits nonzero when the final close fails, and says what is still running.
- `trailhead update` now refreshes the bundled core vault and its search index, as `trailhead install`
  does, so changed core records are searchable without a reinstall. If that step declines or fails,
  the update says why and still completes everything else. The update that brings this change in
  still runs the old code: run `trailhead update` once more to refresh the core vault.
- `lore task next <name>` prints the one record to do next in a spec or task's tree, the same answer
  as Next on Outpost's In flight tab. `--json` gives its kind, name, title and status.
- `/craft:map-stage` places each task it writes beneath its spec and sets the order of the spec's
  children to the order they are meant to be built. Mapping again keeps the children already
  there, plans the order of all of them afresh, and reports the order it replaced.
  Specs mapped earlier are not changed until their stage is mapped again.
- `/craft:map-stage` ends by checking where the spec belongs among its parent's children. When it
  belongs elsewhere now, it sets the parent's order and checks the parent the same way, up to the
  first level where nothing changes, and reports each old order, new order and reason.
- Specs written by `/craft:brainstorm` and tasks written by `/craft:map-stage` carry their stage and
  tier as the labels `craft/stage` and `craft/tier`, in lowercase. Existing records are not changed.
- Docket is gone: the `docket` command and skill, `--no-docket`, and Outpost's Docket page. Order a
  spec's or task's children with `lore record update --child-order` and follow them on Outpost's
  In flight tab. Run `trailhead update` twice: the first run removes the command, the second
  uninstalls the plugin. An install config that names `docket` in `plugins` is refused as an
  unknown plugin, so take it out; a leftover `install_docket_cli` is ignored. The lists under the
  default vault's `sites/docket/` are no longer read and can be deleted.
- `trailhead install` and `trailhead update` now uninstall a plugin that trailhead no longer ships.
- Portage no longer has `portage hold` or `portage release`, and `portage merge` no longer takes
  `--operator-directed` or reads `[release] auto_merge`: a merge runs when the operator says so,
  which the merge skill keeps to, and a group TOML that still sets `auto_merge` is ignored rather
  than refused. A call that passes `--operator-directed` fails as an unknown argument; drop the flag.
  `~/.local/state/portage/holds/` is no longer read and can be deleted. The VCS provider library
  keeps only `pr.merge`.
- `portage eval start` no longer takes `--merge-model` or `--full-bar`, and an eval mapping no
  longer accepts `runner.push_model`, `runner.build_session_runs` or a case's `needs_merge_model`:
  every run holds each case to its own runs and pass bar on the mapping's one model. Let a request
  started before updating finish or discard it: `wait` no longer says its runs were reduced.
- Craft no longer has `/craft:consult` or the `builder` and `advocate` agents; `attacker` and
  `breaker` stay, and spec review still starts them beside the spec reader on a Sensitive spec.
  Spec review no longer asks the operator to approve human-only criteria: `human_only.py` is gone,
  `criterion_gate.py` no longer takes `--ready`, and a manual-check criterion passes the ready gate
  like any other sanctioned method. Ready flip now writes its review stamp under `## Spec review`; a draft that
  already has a `## Gauntlet` section gets a new `## Spec review` section beside it.
  The core vault drops the two test ADRs its current testing ADRs superseded.
- Camp no longer has `camp foreach`, `camp sync`, `camp rebase`, `camp capabilities` or the
  `camp worktree-cleanup` hook handler; each is now an unknown command. Run git in each member, or
  `camp remove` to tear a workspace down. The harness seam drops the methods only their own tests
  called: current session id, session retention setting, session listing and the launch account
  identity.
- `trailhead update` now rewrites each plugin's always-loaded rules file (such as
  `~/.claude/rules/trailhead-outpost.md`), as `trailhead install` does, so a rule changed upstream
  reaches a host on the next update instead of waiting for a reinstall.
- Outpost no longer ships the `/scratch-pad` skill, and its rule no longer tells a session to draw
  a design question as a pad. Pads already built under Outpost's state folder
  (`~/.local/state/outpost/pads/`, with `pad-locks/` beside it) are no longer read and can be deleted.
- Craft no longer ships `/craft:polish` or the `craft:executor` agent: a batch of fix-ups is built
  in the session, with `/craft:build` for anything that needs a pull request. `/lore:correct` no
  longer takes `--unattended`: a change to a security-control value is always asked about.
  Lore no longer treats a task's `## Unattended run` section as pipeline-maintained, so on a done
  task it is authored content like the rest of the body.
- The Outpost dashboard has no login: open it at its plain URL, `http://127.0.0.1:7313/`. It
  answers only requests addressed to this machine's loopback names and refuses a change sent from
  another site's page. `trailhead outpost open` is gone, and nothing reads Outpost's operator
  credential any more. Under Outpost's state folder (`~/.local/state/outpost/`), `operator/` and
  `gateway/` are no longer read and can be deleted.
- Sessions no longer reach Outpost. The `outpost-gateway` command and `trailhead gateway register`
  are gone, with their shims, and the Outpost plugin no longer registers a session when it starts.
  The docket skill no longer asks Outpost where workspaces run when camp cannot, and `docket` no
  longer takes `--workspace-state`: inside the sandbox, an attached entry's workspace state is
  reported unknown. Outpost no longer needs a native build step on macOS. Under Outpost's state
  folder (`~/.local/state/outpost/`), `sessions/` and `registration/` are no longer read and can
  be deleted, as can the checkout's `build/` folder left by the old macOS build step.
- A session can no longer have Outpost create a camp workspace: `outpost-gateway workspace new` and
  `trailhead session-start` are gone, and the docket skill no longer offers to start an entry in a new
  workspace; run `camp new` yourself and `docket attach` the entry. Outpost no longer confines camp
  setup steps, so it no longer needs bubblewrap, socat or ripgrep (Linux) or `sandbox-exec` (macOS)
  for them. The setup policies Outpost kept under `~/.local/state/outpost/gateway-workspaces/` are no
  longer read and can be deleted.
- `outpost-gateway` no longer starts, follows, lists or cancels CI runs: its `run` verbs are gone,
  and Outpost no longer runs workflow jobs on the host. Outpost ignores a `[runs]` table left in its
  `config.toml`. The runner state folders `/var/lib/outpost-runner-engine` and `/var/lib/outpost-runs`
  are no longer read and can be deleted, as can the `outpost-runner` account, the `outpost-run` group
  and `/usr/local/lib/outpost-runner` where a host was provisioned with them.
- Outpost no longer starts hub sessions or drives specs, so the Outpost supervisor no longer needs
  tmux or a harness CLI on its PATH: `trailhead outpost enable` writes a PATH of the trailhead
  shims plus node, git and lore, and `trailhead doctor` reports the supervisor healthy on a host
  without tmux. The Outpost plugin no longer registers an MCP tool server, and the
  `trailhead-gateway-auth-header` shim is no longer built. Outpost's stored forge bot identity
  (`~/.local/state/outpost/forge-identity/`) is no longer read and can be deleted, as can the
  folders of hub and ritual sessions under `~/.local/state/outpost/sessions/`; hub sessions still
  running end with `tmux -L outpost-hubs kill-server`. The supervisor's PATH no longer carries the
  harness CLI's folder (often `~/.local/bin`), so a camp provision step that relied on a tool
  installed only there must name it by its full path.
- The unattended drive loop is removed: the `ranger` CLI and its shim, and the `trailhead`
  subcommands `drive-groups`, `forge-rules`, `pr-state`, `read-outcome` and `broker-header`.
  `trailhead install` and `trailhead update` remove a trailhead-managed shim
  whose binary no longer exists, so the `ranger` shim goes on the next update. The ranger config,
  state and cache folders (`~/.config/ranger`, `~/.local/state/ranger`, `~/.cache/ranger`) are no
  longer read by trailhead and can be deleted.
- `lore distill-queue` lists the specs waiting to be condensed into ADRs, oldest first, and the
  deferred specs no task links to, which are distilled by target. `lore health` gains a fifth
  check, `distill-queue`, that reports the same waiting specs from the same rule, and skips when
  any vault could not be read or holds an unreadable spec or task record. `/craft:distill` builds its sweep queue from `lore distill-queue`
  instead of its own search.
- `lore validate` now fails with a `misfiled-folder` finding for a top-level vault folder that is
  not named for a record kind but directly holds a record (`<n>.md` beside `<n>.json`), such as
  `lessons/` beside `lesson/`, and suggests the kind it may have meant. Nested pairs
  (`sites/<slug>/index.md`), folders with no direct pair and symlinked folders are not reported.
  `lore health` is unchanged.
- `camp env attach local/NAME` (also `<self_name>/NAME`, or a bare name found only on this
  machine) now attaches an environment running on this machine: a background relay, started
  by camp itself with no sshd and no third-party tool, holds each standard port on 127.0.0.1
  and carries connections to the environment's published port. `camp env status`,
  `detach` and the `attached:` line of `camp env ls` name it `local/<group>/<name>`, from any
  directory and whichever camp checkout started it. A bare name found both here and on a host
  is refused as ambiguous and offers `local/NAME`. The already-attached refusal mentions a
  dead link ending on its own only when the existing attachment is an ssh forward. A camp
  from before this change does not recognise a relay (its `status` and `detach` say
  `nothing attached` while the relay holds the ports); to end one without a newer camp, run
  `pkill -U "$USER" -f -- '-m camp[.]env[.]relay -N -o Tag=camp-env:'`. The same line is the way back after
  reverting to a camp without local attach.
- `lore sync --pull-only` now prints one stderr notice per held vault naming why it
  is holding unpublished work (uncommitted changes, N commit(s) not yet published,
  a conflict that could not be integrated) and pointing at `lore sync`. A held
  vault is summarized as `notice: N of M vault(s) holding unpublished work: <names>`
  instead of being counted in `error: … failed to sync`, which now names only
  vaults that genuinely failed; the exit code and `--json` stdout are unchanged.
- `lore sync --pull-only` now reports a vault holding unpublished work as
  `holding` and exits 1, matching the full sync: a vault whose tree is dirty or
  that has commits not on its upstream (or, with no upstream set, not on
  `origin/<branch>`) is `holding`, even when `origin` is unreachable, and any
  other vault is `converged`. An unreachable `origin` used
  to leave the vault out of the `--json` report; it now gets an entry. A vault
  with no `origin` remote is unchanged.
- `bin/trailhead` now runs on the first `python3` in an absolute PATH entry
  that meets the repo's declared `requires-python`, instead of crashing on a
  too-old `python3` (e.g. macOS system Python 3.9 ahead of Homebrew's on PATH).
  Relative PATH entries such as `.` or `.venv/bin` are no longer searched. When
  none qualifies it exits 1 with
  `trailhead: requires Python >=3.11, found Python <version>`.
- `camp` applies the same interpreter search: it no longer runs a `python3`
  found through a relative PATH entry such as `.` or `.venv/bin`, and a PATH
  entry containing `*` is searched literally. It also works when `CDPATH` is
  exported, which previously made it exit before running.
- camp panes now start in their workspace directory even when the tmux
  server's own working directory has been deleted (seen on tmux 3.7c). camp's
  workspace login-shell window now runs tmux's `default-shell` as a login shell
  and no longer consults tmux's `default-command` option.
- `trailhead update` now upgrades your Outpost too, when
  `~/.config/outpost/config.toml` names a `checkout`. After the trailhead
  upgrade it fast-forwards that checkout, reinstalls its dependencies
  (`npm ci`), and rebuilds it, restarting the daemon if it is running. A dirty
  or branchless Outpost checkout refuses the whole upgrade before anything
  moves; an Outpost build or restart that fails rolls Outpost alone back to its
  previous commit and build, keeps the trailhead upgrade, and exits nonzero.
  `trailhead update --check` and the session-start notice also report how far
  the Outpost checkout is behind its tracked branch (`--json` schema version 4
  adds an `outpost` field).
- A new [`INSTALL.md`](INSTALL.md) is written for an agent to follow with you:
  point your agent at it and it walks you through choosing a harness and
  plugins, installing, joining or creating lore vaults, and setting up Outpost.

- **Breaking:** camp no longer takes over tmux's prefix+`c`. Creating a
  workspace session installs no key binding, so prefix+`c` opens an ordinary
  shell window everywhere, and `camp window unbind` is gone with the binding it
  removed. Start a conversation by running `claude` in any pane of the
  workspace session: the camp plugin now ships a SessionStart hook that records
  each conversation against the tmux window it started in (one per window — a
  resume or `/clear` replaces the window's earlier one), so reaching the
  workspace through the door after its session has died still brings every
  recorded conversation's window back. A tmux server still carrying the old
  binding keeps it until the server restarts, or until
  `tmux bind-key -T prefix c new-window` puts the stock binding back.
- Every pane in a workspace's tmux session now starts on the group's declared
  `[launch] account` with the harness's parent-session variables removed —
  the first pane and any pane opened by hand, not only the window prefix+`c`
  used to compose. camp states the scrub and the account on the session itself
  when it creates (or resurrects) it, overriding whatever the tmux server's
  own environment carries, such as a server started from inside an agent
  session. A group whose declared account camp cannot bind now refuses to
  create the session instead of opening it on the wrong account.

- **Breaking:** A record create, a record update, or a default `lore flush` no
  longer waits on a commit-and-push round trip — each schedules its own
  debounced, single-flight `lore publish --vault NAME` for the vault it wrote,
  in the background, and returns immediately. `lore flush --wait` keeps the
  previous default: the full commit → pull → push flow, run in-process, before
  flush returns. `lore flush --no-sync` is unchanged (no git action of any
  kind). A vault with `auto_publish: false` in `config.json` is opted out of
  the write-triggered publish entirely; it still requires an explicit
  `lore sync` (or `lore flush --wait`) to converge. A `shared: true` vault now
  publishes automatically by default too, unless it sets `auto_publish: false`
  itself — the write-triggered path no longer exempts shared vaults the way
  `lore flush`'s old sync tail did. If the last automatic publish for a vault
  did not succeed, the next `lore record create`/`update` into it prints one
  stderr line naming the vault and `lore sync` as the remedy.
- A resolver failure reported by `lore sync` is now worded plainly and carries
  no version-control vocabulary: the messages that embedded git's own stderr,
  or named a rebase, now say what could not be done in terms of the vault. The
  text is the same on every host, because these failures are raised before the
  host's `makes_vault_content` declaration is consulted and so cannot be worded
  per host — which is what a host declaring it authors nothing requires. Git's
  account of the failure is not lost: it is written to the failed-vault marker
  under `state_dir("lore")/resolve`, where anyone debugging the host reads it.
  Wording only — no outcome, exit code, or `--json` field changes. The
  interactive `lore resolve take` / `take-file` verbs are unchanged: a person
  who typed one is in a version-control workflow and git's detail is useful to
  them.

- **Breaking:** `lore sync` no longer aborts a rebase conflict and reports a
  `lore resolve` remedy with a non-zero exit at either replay site (the pull's
  rebase, the push's moved-history replay). It now hands the conflict to the
  resolver: a conflict every side moved a disjoint field on settles field-wise
  and publishes automatically (`published`, exit 0, no remedy printed — a
  script or cron wrapper keyed on the old non-zero exit for this case now sees
  zero). A conflict that genuinely needs a person's judgment reports the new
  `awaiting-person` outcome instead of `holding` (still exit non-zero) and
  leaves the vault clean and diverged, marked held, for `lore resolve <vault>`
  to settle by hand. `SYNC_OUTCOMES` and the `--json` schema gain the
  `awaiting-person` literal; nothing is retired. A `holding` outcome now also
  carries a `reason` (`policy-failure` or `remote-rejection`) distinguishing a
  resolver failure from a forge rejection.
- A host can now declare in lore's own `config.json` whether it authors vault
  content, with `"makes_vault_content": false`. On a host that declares itself
  a non-author, a conflict the structure cannot settle no longer waits for a
  person: the vault is reset to the published history and ends `converged`,
  discarding that host's unpublished commits rather than parking them. Those
  commits are not destroyed outright — they stay reachable by sha through the
  vault's reflog, so they survive until the reflog expires them (30 days by
  git's default) or a `gc` prunes them, not indefinitely. No version-control
  vocabulary reaches the person either way. The key is
  host-local by design — read from this host's config file, never from any
  vault's contents — so nothing a teammate syncs can flip a host into
  discarding its own work. It is also fail-safe: a missing file, unreadable
  file, invalid JSON, or an absent key all read as *author*, the branch that
  keeps work. A key that is present but not a boolean is refused rather than
  coerced; that vault reports `holding` with reason `policy-failure` and the
  rest of the sweep continues.
- `scripts/bootstrap-venv` creates and converges the project `.venv` carrying
  pytest and pytest-xdist, and `.envrc` now calls it rather than carrying its
  own copy. The bootstrap has one home, so a caller that cannot rely on direnv
  reaches the same venv: direnv trusts by path, so every git worktree starts
  untrusted, and a non-interactive shell never loads direnv at all. The script
  picks the newest 3.11+ interpreter on PATH and exits non-zero naming the floor
  when there is none, instead of silently leaving no venv behind.
- `CLAUDE.md` now tells agents to invoke `.venv/bin/python` explicitly. An
  agent's tool calls run in a non-interactive shell, where bare `python3` is the
  system interpreter — 3.9 on macOS — and the root `pyproject.toml`'s `-n auto`
  fails against it for want of xdist.

- The leak gate now runs as a pre-commit hook for this repo. `pre-commit
  install` wires it alongside ruff and the Conventional Commits check, so a
  private string on a shippable plugin surface is refused at commit time
  rather than after it ships. A committed denylist of structural seams gives
  the gate a floor that holds on every machine and on CI; the machine-local
  denylist of identifying tokens layers on top through the gate's new
  `--optional-denylist`, which is skipped silently when absent so a fresh
  clone is not blocked. Run it by hand with `scripts/leak-gate`.
- `trailhead update` refuses a tracked upstream branch whose name is
  option-shaped. Reading the branch from git rather than from a file is not
  on its own enough to make it safe as a git argument: only `git branch`
  rejects a name beginning with `-`, so a remote named `--output=<path>` with
  a matching remote-tracking ref makes git report that name back as the
  upstream, and `git diff` then parses it as an option and truncates that
  path.
- An update check no longer goes permanently inconclusive when the wired
  commit is force-pushed away, amended, or garbage-collected. That hop
  reports as unknown on its own while the checkout-versus-branch verdict
  stays correct.
- `trailhead update` no longer refuses a checkout that is merely ahead of its
  tracked branch as "diverged". A checkout carrying local commits has nothing
  to fast-forward, so a stale install on top of one is re-wired instead of
  being turned away with a merge command that would do nothing.

- The install provenance stamp now records only the checkout path and the
  commit that was wired — the two values that cannot be re-derived later. The
  tracked upstream branch and the `origin` URL are read live from the checkout
  at check time. The only stamped value still reaching git is the checkout
  path, as the `-C` argument, which consumes the token after it whatever its
  shape. `trailhead update --check --json` moves to schema
  version 3.
- `trailhead update` now reports the two gaps separately: how far your install
  is behind the checkout it was wired from, and how far that checkout is
  behind its tracked branch. Previously the checkout-versus-branch count was
  reported as though it were the install's, and an install left stale by a
  manual `git pull` was reported as up to date. Applying an upgrade in that
  state now re-wires instead of doing nothing.

- Closed a fence-containment bypass in the changelog delta shown at session
  start. The sanitizer preserves ZWJ and the directionality marks so emoji
  sequences and bidi prose render correctly, but those codepoints are
  invisible, so backticks interleaved with them stepped around a fence check
  keyed on the literal ``` substring and reached the agent as a working
  closing fence. Any run of three or more backticks joined only by
  zero-width or directionality codepoints is now neutralized, in both the
  producer and the hook's independent re-check.
- The stamp's `sha` validator is anchored with `\A`/`\Z`, so a value with a
  trailing newline is no longer accepted as an exact 40-character sha.

- Fixed two critical argument-injection vulnerabilities in `trailhead update`,
  both reachable unattended from the SessionStart hook: an option-shaped
  branch name (e.g. `--upload-pack=<command>`) could be parsed by `git fetch`
  as an option and execute an attacker-supplied command; an option-shaped
  `sha` (e.g. `--output=<path>`) could be parsed by `git diff` as an option
  and overwrite an arbitrary file. `git fetch`/`merge`/`merge-base` now insert
  `--` before the ref wherever git accepts an end-of-options marker, the
  tracked upstream branch is refused if it is option-shaped, and the stamp's
  `sha` is rejected outright unless it is exactly 40 hex characters — the general rule is that no value
  read from the stamp may reach a git argv position without being validated to
  a shape that cannot be parsed as an option.
- Fixed `trailhead update`'s rollback guarantee: a failing `claude plugin
  install` call (registering the marketplace, installing a tool, or the
  install half of a rewire) is now detected via its returncode and raises,
  so a failed re-wire during an upgrade correctly triggers the checkout
  rollback instead of silently advancing the provenance stamp past a wire
  that never happened. A failing `claude plugin uninstall` remains tolerated
  by design — a rewire's uninstall half and a plain uninstall's own call are
  both self-heal steps that must not block the install/removal that follows.
- `trailhead update` now resolves its config before mutating anything, rolls a failed re-wire back
  to the checkout's actual pre-upgrade HEAD (rather than the stamped sha),
  and reports rollback failures truthfully instead of always claiming
  success.
- Credential redaction in reported git errors now also covers the bare-token
  HTTPS form and `ssh://` URLs. The stamp's
  checkout-path confinement check now fails closed when neither `HOME` nor
  `USERPROFILE` is set, matching the SessionStart hook's own independent
  check, and accepts `USERPROFILE` alongside `HOME` so the feature isn't
  silently disabled on Windows. A stamp that exists but was rejected
  (confinement, a malformed `sha`, malformed JSON) is now reported
  distinctly from one that was never written, in `trailhead update --check`,
  `trailhead update`, and `trailhead doctor`.
- The changelog-delta sanitizer used by `trailhead update --check` now also
  strips C1 control codepoints, carriage returns, and bidirectional-override
  /isolate/BOM characters, while preserving a tab, the zero-width joiner
  (needed for multi-codepoint emoji), and the left-to-right/right-to-left
  marks (needed for legitimate bidirectional prose) that an earlier pass
  over-broadly stripped. `_run_git` no longer lets a subprocess's
  non-UTF-8 output escape as an unhandled `UnicodeDecodeError`.
- `trailhead update` (no `--check`) now performs the upgrade: fast-forwards the
  stamped checkout, re-wires plugins, and refreshes the provenance stamp.
  Requires an interactive confirmation or `--yes`; `--dry-run` previews with no
  mutation. A dirty or diverged checkout refuses without changing anything, and
  a re-wire failure after a successful fast-forward rolls the checkout back to
  its pre-upgrade sha and restores the prior wiring.
- New first-party `trailhead` plugin, installed by default: a SessionStart
  hook checks whether the install is behind its source checkout and, if so,
  adds a notice to the session's context naming the commit count and the
  command to run, with the changelog delta carried inside a delimited
  untrusted-content block. It never upgrades on its own, degrades to silence
  on any failure, and repeats at most once a day. Disable it with
  `session_start_update_check = false` in your config or the
  `TRAILHEAD_DISABLE_UPDATE_CHECK` environment variable (which always wins).
