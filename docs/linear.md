# Set up trailhead in Linear's cloud coding agent

Linear prepares a sandbox with a script before its coding agent starts. In Linear, open **Workspace
settings → Linear Code → Environments**, pick or create the repository's environment, and paste this
into its **Prepare script**:

```bash
#!/usr/bin/env bash
set -euo pipefail

rm -rf "$HOME/trailhead-src"
git clone -q --depth 1 https://github.com/trailhead-ai/trailhead.git "$HOME/trailhead-src"
"$HOME/trailhead-src/bin/trailhead" install --harness linear \
  --vault-repo YOUR-ORG/YOUR-VAULT --vault-key-secret VAULT_DEPLOY_KEY
```

No team vault? Leave out the last line and the `\` before it. The install says that it skipped the
vault, and `lore` keeps records in an empty vault that lasts as long as the sandbox.

## Give it the vault's key

1. Make a key pair with no passphrase: `ssh-keygen -t ed25519 -N '' -f vault-key`.
2. Add `vault-key.pub` to the vault's repository on GitHub as a deploy key, **without** write access.
3. In the same environment, add a variable named `VAULT_DEPLOY_KEY`, paste the whole of `vault-key` as
   its value, and **check Secret**. Linear then gives it to the prepare script only. A variable that is
   not a secret is visible to the agent, and trailhead cannot change that.
4. Save, then choose **Refresh environment**.
5. Delete both files.

Linear says an environment's secrets are visible to anyone who can run a session in it, so use a key
that can read this one repository and nothing else.

It does not matter if Linear drops the key's line breaks: the install rebuilds them. When part of the
key is missing, the install fails and says so, without printing the key. The key is on disk only
while it is checked and while the vault is cloned. If the prepare script is killed outright in those
seconds, the key file can stay behind, so refresh the environment before anyone starts a session.

## What the agent gets

| What | Where |
|---|---|
| Skills | `~/.agents/skills/` and `~/.claude/skills/`, one folder each |
| Rules | `~/.claude/rules/trailhead-*.md` |
| `lore`, `portage`, `trailhead` and `camp` | `~/.local/bin`, and on PATH through `.bashrc` and `.profile` |
| The team's vault | `~/.local/state/lore/vaults/<name>`, without its `sites/` folder |

The vault's name is its repository's name without `-vault` at the end. In a fresh sandbox it becomes
lore's default vault, so `lore record create` saves there. If lore already had a default vault, that one
stays the default, and `lore record create --vault <name>` saves to the team's. Those records stay in the sandbox: the key cannot push, and it is
gone by the time the agent starts.

Linear documents the two skills folders. It does not say whether its agent reads `~/.claude/rules`; to
be sure the agent follows a rule, paste it into the environment's **Custom guidance**.

Linear starts sessions from a snapshot of the prepared sandbox. The vault and trailhead are as old as
that snapshot: choose **Refresh environment** to get newer ones. If the prepare log then says the vault
"is already registered; left as it is", the sandbox was reused and the vault was not updated. To fetch
it again, put `rm -rf ~/.local/state/lore` at the top of the script; this also deletes any records
saved only in that sandbox.

When the sandbox has no global git identity, the install sets one (`Linear agent`), because `lore`
signs records with it. To sign as someone else, set `git config --global user.email` before the
install.
