# trailhead

An AI-native installer for a suite of agent-plugins — **lore** (project memory),
**camp** (worktree orchestration), **craft** (dev rituals), and **portage** (PR
lifecycle) — into your AI code harness.

trailhead is designed to be driven by an agent. There is no package to download:
you clone the repo and run one command (or hand the repo to your agent and point
it at this README). Everything is CLI- and config-driven, so an agent can install
exactly the pieces you want, into exactly the harness you use.

---

## Quick start (humans)

Clone the repo and run the installer. It auto-detects your harness (e.g. a
`~/.claude` directory → Claude Code), installs every agent-plugin, and puts the
`camp`, `lore`, `portage`, and `trailhead` CLIs on your PATH — no prompts:

```sh
git clone <this-repo> trailhead
cd trailhead
./bin/trailhead install
```

`bin/trailhead` runs straight from the checkout — no `pip install` needed
(Python ≥ 3.11, zero third-party dependencies).

After install, **restart your shell** (so `camp`/`lore`/`portage` resolve) and **start a
fresh Claude Code session** (so the plugins load).

If trailhead can't find any harness, it still installs the CLIs, warns you, and
exits non-zero — re-run with `--harness <name>` to install the plugins.

---

## Quick start (agents)

**Humans:** you can hand the whole setup to your agent. Tell it:

> Read https://github.com/trailhead-ai/trailhead/blob/main/INSTALL.md and set
> trailhead up for me.

**Agents:** [`INSTALL.md`](INSTALL.md) is your guide. It is eight idempotent
steps that prepare the computer as a host: install trailhead, a forge
credential, Outpost, the lore vault copies, unattended commit signing, whether
this host makes vault content, and the supervisor entry that keeps Outpost
running. It ends by running `trailhead doctor`, and the host is prepared only
when doctor's last line reads `HOST READY`. The flags step 1 uses are
summarized here:

- **Install everything into the detected harness:** `./bin/trailhead install`
- **Target a specific harness:** `./bin/trailhead install --harness claude_code`
  (repeatable; canonical names come from `trailhead/harness/`).
- **Set up Linear's cloud coding agent:** `./bin/trailhead install --harness linear`, from the
  setup script in the [Linear guide](https://trailhead-ai.github.io/docs/linear.html).
- **Install a subset of plugins:** `./bin/trailhead install --plugin lore --plugin craft`
- **Fine-grained control** (which subagents/skills, local overrides, multiple
  harnesses): write a config file and pass `--config` (see *Config files* below).
- **Add support for a new harness** (Codex, OpenCode, …): implement the
  `Harness` interface in [`trailhead/harness/base.py`](trailhead/harness/base.py)
  and register it in [`trailhead/harness/__init__.py`](trailhead/harness/__init__.py).
  `install`/`uninstall` are harness-agnostic; they compose generic plugin trees
  and delegate the harness-specific registration to your implementation.

---

## CLI

```sh
trailhead install      # install plugins into your harness(es) + the camp/lore/portage CLIs
trailhead uninstall    # remove the ENTIRE install (all plugins + CLIs); keeps your data
trailhead doctor       # read-only report of what's installed
trailhead update       # check for (or apply) an upgrade from your source checkout
```

### `install` flags

| Flag | Meaning |
|---|---|
| `--harness <name>` | Target a harness explicitly (repeatable). Default: auto-detect. |
| `--plugin <name>` | Install only these agent-plugins (repeatable). Default: all. |
| `--no-camp` / `--no-lore` / `--no-portage` | Skip installing/updating that CLI onto PATH. |
| `--vault-repo <owner/repo>` and `--vault-key-secret <name>` | Clone a team's private lore vault and register it, with the read-only deploy key held in the environment variable `<name>`. |
| `--config <path>` | Drive the install from a TOML config (absolute, or relative to the repo `config/` dir). Default: `config/default.toml`. |
| `--quiet` / `--json` | Suppress progress / emit a machine-readable summary. |

CLI flags are **runtime overrides** of the config file. `--plugin` replaces the
resolved plugin set; `--harness` overrides detection.

**Upgrades are additive.** Re-running `install` only adds — removing something
from your config never removes it from the install. To remove pieces, run
`uninstall` and re-install with a narrower config.

**`uninstall` is all-or-nothing.** It removes every plugin from every harness and
all three CLIs. Your data is kept (the lore vault, camp groups, and each plugin's
harness data dir survive a later re-install).

---

## Staying up to date

`trailhead install` writes a small provenance stamp — just the checkout path
and the commit that was wired, the two things that can't be re-derived later.
`trailhead update` reads it back:

```sh
trailhead update --check   # read-only: are we behind our source checkout?
trailhead update            # fetch, fast-forward, and re-wire — asks first
trailhead update --yes      # same, without the interactive confirmation
```

`--check` runs a read-only `git fetch` against the stamped checkout (throttled
to at most once every 24h) and reports two gaps: how far your install is
behind the checkout it was wired from, and how far that checkout is behind its
tracked branch. They move independently — pulling the checkout without
re-running `install` widens the first and closes the second. It also reports
the added lines of `CHANGELOG.md` between your installed commit and the
tracked branch.
Applying the upgrade always asks for confirmation first (or requires `--yes`
non-interactively) — nothing is ever pulled or re-wired without it. If a
re-wire fails partway through, the checkout is rolled back to its pre-upgrade
commit and re-wired again, so a failed upgrade is a no-op rather than a
half-upgraded install.

If Outpost is configured (its `~/.config/outpost/config.toml` names a
`checkout`), `trailhead update` upgrades it in the same run, after trailhead
itself: it fast-forwards the Outpost checkout, reinstalls its dependencies
(`npm ci`), and rebuilds it, restarting the daemon if it is running. Both
checkouts are checked before anything moves, so a dirty Outpost checkout
refuses the whole upgrade. If the Outpost step fails, Outpost alone is rolled
back to its previous commit and build, and the trailhead upgrade is kept.
`--check` reports the Outpost checkout's gap on its own line.

The `trailhead` plugin (installed by default alongside the others) carries a
SessionStart hook that runs this same check at the start of a session and, if
you're behind, adds a short notice — with the changelog delta — to the
agent's context. It never upgrades on its own; it only tells you and names the
command to run. The notice repeats at most once a day even if you ignore it,
and `trailhead doctor` always shows the outcome of the last check. Disable it
entirely by setting `session_start_update_check = false` in your config (see
below) or the `TRAILHEAD_DISABLE_UPDATE_CHECK` environment variable, which
always wins over the config value.

---

## Config files

The `install` step is driven under the covers by a resolved config.
The shipped default, [`config/default.toml`](config/default.toml), installs
everything. Drop your own `*.toml` files in `config/` — everything there except
`default.toml` is gitignored, so your configs never create noise in a checkout.

A config can pick harnesses, plugins, and — going further than the CLI — the
exact subagents/skills per plugin, plus local file overrides:

```toml
install_camp_cli = true
install_lore_cli = false
install_portage_cli = true

# Top-level default plugin set, applied to every detected/--harness harness.
plugins = ["camp", "lore", "craft", "portage", "outpost"]

[[harness]]
name = "claude_code"
plugins = ["camp", "lore", "craft", "portage", "outpost"]

[[harness]]
name = "codex"

    # Map form: pick specific subagents/skills (omit a key to mean "all").
    [[harness.plugins]]
    name = "craft"
    subagents = ["attacker", "breaker"]
    skills = ["build"]

    # Override form: point a subagent/skill at your own file or directory.
    [[harness.plugins]]
    name = "lore"
        [[harness.plugins.subagents]]
        name = "researcher"
        file_path = "/path/to/custom/researcher.md"
        [[harness.plugins.skills]]
        name = "search"
        file_path = "/path/to/custom/search"
```

A plugin written as a bare string (`plugins = ["camp"]`) expands to **all** of its
subagents and skills. The full schema and resolution rules live in
[`trailhead/install_config.py`](trailhead/install_config.py).

---

## What's included

| Tool | What it covers |
|---|---|
| `lore` | Agent-native project memory — capture, recall, sessions |
| `camp` | Worktree + group orchestration across repos |
| `craft` | Dev rituals — brainstorm, spec review, test-first build, review |
| `portage` | Filing, picking up and settling issues, running eval cases for a session, and merging a group's PRs in order |
| `cairn` | Occasional maintenance passes: consolidate lessons, retire eval cases. Opt-in: add `"cairn"` to an install config's `plugins` |

`camp` and `lore` also ship standalone CLIs (`camp`, `lore`) that trailhead puts
on your PATH.

## Contributing

If you (or your agent) are contributing, read [`docs/vision.md`](docs/vision.md) first.

Wire up the commit hooks once per clone:

```bash
pip install pre-commit && pre-commit install
```

That installs all three: `ruff` on the staged Python, a Conventional Commits
check on the message, and the **leak gate**, which refuses a commit that would
ship a private string on a plugin surface. The gate reads
`scripts/leak-gate-seams.denylist` (committed — structural seams that identify
nobody) and layers on `~/.claude/leak-gate.denylist` when that machine-local
file of identifying tokens is present. Run it by hand with `scripts/leak-gate`.

Every user-visible change gets a [`CHANGELOG.md`](CHANGELOG.md) entry under
`## [Unreleased]`, in [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
format, as part of the same change.

## Tool READMEs

- [lore](tools/lore/README.md) — skills, recall mechanics, vault layout
- [craft](tools/craft/README.md) — agents and skills
- [camp](tools/camp/README.md) — worktree commands, group config
- [portage](tools/portage/README.md) — the file, pickup, settle and merge skills, and the eval runner

## License

Apache-2.0. See [LICENSE](LICENSE).
