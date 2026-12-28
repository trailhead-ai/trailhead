# Security posture — credential scrub and untrusted-value validation

Two rules every craft surface applies, stated once here so no citing surface restates them.

## Credential-pattern scrub

**Credential-pattern scrub (mechanical, runs first).** This is the general rule for the whole run,
not one phase's step: **any finding or note text entering a record body or a report — session
candidates, `blocked` bodies, task-body notes from the per-task loop, raw command stderr quoted into
either — runs through this list first.** A vault is git-backed and has its own push path, so a
credential transcribed into a task body ships as surely as one committed to code. Report bodies are
**summarized, never captured verbatim** — quote only `file:line` references for anything caught. Run
the text through this credential-pattern scrub regex list and drop/redact any match rather than
capturing it:

- **Key-like tokens with an arrow separator** —
  `(?i)(secret|token|passwd|password|api[_-]?key)[A-Za-z0-9_-]{0,64}['"]?(?:\s*=>\s*(?:"[^"]*"|'[^']*'|\S+)|\s{0,8}->\s{0,8}(?:"[^"]*"|'[^']*'|(?=\S{6})(?=[^\s\d]{0,63}\d)\S+))`;
  the key-like pattern's keyword list with `=>` or `->` as the separator. A `=>` takes any unquoted
  value, with any whitespace around it. A `->` value counts only when it is at least six characters
  with a digit in its first 64, so `def get_token -> str` and `rename refresh_token -> access_token`
  pass untouched. It is its own pattern and sits first so the arrow runs first: the key-like one
  would otherwise redact only up to the `=` of `=>` and leave the value behind, so the value is
  never left behind; the key-like separator class stays `[=:]`
- **Key-like tokens** —
  `(?i)(secret|token|passwd|password|api[_-]?key)[A-Za-z0-9_-]{0,64}['"]?\s*[=:]\s*(?:"[^"]*"|'[^']*'|\S+)`;
  the trailing character class, bounded at 64 characters so matching stays linear on repeated
  keywords (a longer compound name is the documented edge), is load-bearing: it lets the keyword
  carry qualifier text before the separator, which is what catches `SECRET_KEY=`,
  `AWS_SECRET_ACCESS_KEY=`, and `API_KEY_ID=`. A keyword anchored straight to `[=:]` walks past
  every compound name. The optional quote before the separator catches a JSON-quoted key
  (`"password": "…"`), and the quoted-value alternatives take a value containing spaces whole rather
  than stopping at the first one.
- **Vendor fixed-prefix tokens, wrapped and short-lived forms** —
  `(?i)\b(xoxe(?:\.xox[a-z])?-[A-Za-z0-9-]{20,}|(?:sk|rk)_test_[A-Za-z0-9]{16,}|whsec_[A-Za-z0-9]{24,}|(?-i:ASIA[0-9A-Z]{16}))(?:\b|(?<=\.))`
  — further issuer prefixes (Slack refresh, Stripe test and webhook, AWS temporary key IDs), listed
  before the pattern below because a Slack refresh token can wrap a user token (`xoxe.xoxp-…`), and
  the inner prefix must not match first
- **Vendor fixed-prefix tokens** —
  `(?i)\b(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}|gho_[A-Za-z0-9]{36}|glpat-[A-Za-z0-9_-]{20}|xox[baprs]-[A-Za-z0-9-]+|(?:sk|rk)_live_[A-Za-z0-9]+|AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9_-]{32,}|github_pat_[A-Za-z0-9]{22}_[A-Za-z0-9]{59}|gh[sur]_[A-Za-z0-9]{36}|np[m]_[A-Za-z0-9]{36}|xapp-[0-9]-[A-Za-z0-9-]+|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*)(?:\b|(?<=\.))`
  — issuer-shaped credentials identifiable on their own, with no `key=` preamble to trip the pattern
  above
- **URL userinfo** — `[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@` — a password carried in a remote or
  service URL, which none of the patterns above matches
- **Bearer / api-key / Basic shapes** — `(?i)bearer\s+[A-Za-z0-9._\-+/=~]+`,
  `(?i)api[_-]?key['"]?\s*[:=]\s*['"]?[A-Za-z0-9._\-]{16,}`,
  `(?i)authorization['"]?\s*[:=]\s*basic\s+\S+`
- **Command-line flags** —
  `(?i)(?<!-)--(?=[A-Za-z0-9_-]{0,255}?(?:secret|token|passwd|password|api[_-]?key))[A-Za-z0-9_-]{0,1024}+\s+\S+`
  — a secret passed as the next word after a flag such as `--password`; the flag name is bounded
  (the keyword must fall in its first 255 characters, the whole name within 1024) and the keyword is
  found by a lookahead, so matching stays linear on a long run of `-`
- **Prose statements** — `(?i)\b(password|passwd|passphrase)\s+(is|was)\s+\S+` — "the password is
  …"; narrowed to these three words so ordinary talk of tokens and secrets is left alone
- **High-entropy literals** — `\b[A-Za-z0-9+/]{32,}={0,2}\b` (base64/hex-shaped secrets),
  `\b[A-Fa-f0-9]{40,}\b`. `/` is in the base64 alphabet, so the first also matches a long file path;
  a match with at least two `/` whose parts are each lowercase letters alone, the last part
  excepted, which may be letters of either case (tools/craft/plugins/craft/skills/build/SKILL), is a
  path and is left alone, since every secret format above has digits, or capitals spread through it
- **PEM private-key blocks** — `-----BEGIN [A-Z ]*PRIVATE KEY-----` (the high-entropy pattern
  catches the body but not this header, so pin it separately)

Prefer over-matching to under-matching: this list is a tripwire, and a false hit costs one manual
look. **Known blind spot:** a binary file's diff renders as `Binary files … differ` rather than
content, so a credential inside a binary artifact is invisible to every pattern above — a change
that adds binary files needs a manual look regardless of what the patterns return.

## Untrusted-value validation

Any value sourced from vault-writable input — a task-body field, a label value, an operator- or
vault-supplied string — that will be substituted into a command or a path is untrusted input, since
a vault is shared-write and a craft repo's own generated prose can also carry attacker-influenced
text. Validate it against the safe-value shape `^[A-Za-z0-9._/-]+$` before any substitution: no
quotes, no whitespace, no shell metacharacters. A value that fails validation is never substituted,
quoted, or escaped in — refuse the operation and report the suspected mis-wired or malicious value
instead of silently omitting it or falling back to a default. That shape alone still admits `..` and
a leading `/`, so a value that resolves to a filesystem path additionally needs the traversal checks
the consuming site states — this document fixes the shape every site validates against, not each
site's own path-resolution rule.

**Known inlined copies of the safe-value regex.** `brainstorm/SKILL.md`, `distill/SKILL.md`,
`map-stage/SKILL.md` and `review/SKILL.md` apply this shape unprompted at
their own substitution sites, so each keeps its own literal copy of `^[A-Za-z0-9._/-]+$` rather than
dispatching here to read it — that is exactly what keeps the check inline at the point it fires. A
later change to the canonical shape above must walk these four sites too, or they drift silently out
of sync with the rule this document states. The cairn plugin ships its own copy of this document
for its consolidate skill (`tools/cairn/plugins/cairn/skills/_shared/security.md`); a change here
is made there too.
