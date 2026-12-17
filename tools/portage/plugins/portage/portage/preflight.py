"""The checks a session runs before it pushes, over the commits the push would send.

Two boundary checks, each read from git and never from a summary of it:

- **Signed commits.** Every commit carries a signature header (`gpgsig` or `gpgsig-sha256`). Presence is
  what is checked, not whether this machine can verify the signature: verification depends on local trust
  configuration (`gpg.ssh.allowedSignersFile`) that has nothing to do with whether the commit was signed.
- **Secret scan.** No added line and no commit message carries credential-shaped text: a literal value assigned
  to a secret-named key, a known key format, a private-key block, a URL with a password, or a basic or bearer
  authorization header. A type annotation, an environment lookup, a commit id or the word `bearer` alone is
  not one. Merge commits' own changes (each against every parent) and files marked `-diff` are read too.

**What the push would send.** Every commit on HEAD that no `origin` remote-tracking ref holds: the branch's own
upstream copy and any other branch on the remote (such as a newer main the branch was rebased onto) both count as
already sent.

**Fail-closed.** A git call that errors (not a repository, unreadable history, an upstream ref naming a
missing object) is never a pass: the result says the check could not run.

**Never echoes a match.** A finding names the file, or the commit id for a commit message, never the text that
matched, so the output can be pasted anywhere.

This is a tripwire for accidental leakage. It cannot stop an author who shapes bytes to evade a pattern.
Reads run git as a subprocess directly, so no shell output filter can shorten what is scanned.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field

SCAN_WINDOW = 16384
SCAN_OVERLAP = 4096
SCAN_KEY_ASSIGNMENT = re.compile(
    r"(?i)(?:(?:secret|token|passwd|password|passphrase|credential|api[_-]?key|private[_-]?key)[A-Za-z0-9_-]{0,40}|"
    r"(?<![A-Za-z])(?:pwd|pass|auth))['\"]?\]?\s*(?::\s*[A-Za-z_][\w.\[\], |]{0,40}\s*=|[=:])\s*"
    r"(?:(['\"])(?=[^'\"\s]*\d|[^'\"\s]{16})[^'\"\s]{8,200}\1|"
    r"(?=[A-Za-z0-9_+/.=$!#@%^&*~-]{16,512}(?:\s|$))(?=\S{0,512}\d)\S{16,512})"
)
SCAN_KEY_FORMATS = re.compile(
    r"\b(?:AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,255}|"
    r"glpat-[A-Za-z0-9_-]{20}|xox[baprs]-[A-Za-z0-9-]{10,100}|(?:sk|rk)_live_[A-Za-z0-9]{8,99}|AIza[0-9A-Za-z_-]{35}|"
    r"sk-[A-Za-z0-9_-]{32,256}|npm_[A-Za-z0-9]{36}|whsec_[A-Za-z0-9]{24,99}|"
    r"eyJ[A-Za-z0-9_-]{8,1024}\.eyJ[A-Za-z0-9_-]{8,1024}\.[A-Za-z0-9_-]{0,1024})"
)
SCAN_OTHER = re.compile(
    r"-----BEGIN [A-Z ]{0,20}PRIVATE KEY(?: BLOCK)?-----|"
    r"(?<![a-z0-9+.-])[a-z][a-z0-9+.-]{0,20}://[^/\s:@]{0,128}:[^/\s@]{1,256}@|"
    r"hooks\.slack\.com/services/T[A-Za-z0-9]{1,32}/B[A-Za-z0-9]{1,32}/[A-Za-z0-9]{16,64}|"
    r"(?:AccountKey|SharedAccessKey)=[A-Za-z0-9+/]{20,200}|"
    r"(?i:authorization['\"]?\s*[=:]\s*['\"]?(?:basic|bearer)\s+[A-Za-z0-9._~+/=-]{16,512})"
)
SCAN_WHITESPACE = re.compile(r"\s{2,}")
SCAN_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
SIGNATURE_HEADERS = ("gpgsig ", "gpgsig-sha256 ")


class CouldNotCheck(Exception):
    """git could not list or read the commits the push would send."""


@dataclass
class Result:
    commits: int = 0
    unsigned: list[str] = field(default_factory=list)
    credentials: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.unsigned and not self.credentials


def credential_shaped(text: str) -> bool:
    """Whether a line carries a credential. Each run of whitespace is read as one space, so the only unbounded
    repeats (`\\s*` between a key and its value) match at most a few characters; the line is then read in windows of
    SCAN_WINDOW characters that overlap by SCAN_OVERLAP, longer than any pattern's longest match, so a match is whole
    in some window wherever it sits. Each window costs bounded time and the line costs time linear in its length."""
    text = SCAN_WHITESPACE.sub(" ", text)
    step = SCAN_WINDOW - SCAN_OVERLAP
    for start in range(0, max(len(text) - SCAN_OVERLAP, 1), step):
        window = text[start:start + SCAN_WINDOW]
        if SCAN_KEY_ASSIGNMENT.search(window) or SCAN_KEY_FORMATS.search(window) or SCAN_OTHER.search(window):
            return True
    return False


def _git(repo: str, args: list[str]) -> subprocess.CompletedProcess:
    """Run git and decode its output without newline translation: a lone carriage return stays inside its line, so
    the hunk line counts `_added_lines` reads stay true."""
    try:
        done = subprocess.run(["git", *args], cwd=repo, capture_output=True)
    except OSError as exc:
        return subprocess.CompletedProcess(["git", *args], 127, "", str(exc))
    return subprocess.CompletedProcess(done.args, done.returncode, done.stdout.decode("utf-8", "replace"),
                                       done.stderr.decode("utf-8", "replace"))


def _out(repo: str, args: list[str]) -> str:
    done = _git(repo, args)
    if done.returncode != 0:
        raise CouldNotCheck(f"git {args[0]} failed")
    return done.stdout


SPAN = ["HEAD", "--not", "--remotes=origin"]


def _added_lines(diff: str):
    """(file, text) of every line a `git log -p` output adds, read by the diff's structure: a hunk header's counts
    say how many lines follow it, so a content line that begins `++ ` is never taken for a `+++ ` file header."""
    lines, i, path = diff.split("\n"), 0, ""
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.startswith("+++ "):
            path = line[4:].split("\t")[0].removeprefix("b/")
            continue
        hunk = SCAN_HUNK.match(line)
        if not hunk:
            continue
        old, new = (int(n) if n is not None else 1 for n in hunk.groups())
        while (old > 0 or new > 0) and i < len(lines):
            body = lines[i]
            i += 1
            if body.startswith("+"):
                new -= 1
                yield path, body[1:]
            elif body.startswith("-"):
                old -= 1
            elif not body.startswith("\\"):
                old, new = old - 1, new - 1


def _commit_object(repo: str, sha: str) -> tuple[str, str]:
    """(header, message) of a commit object: the header ends at the first blank line, and nothing after it can sign."""
    header, _, message = _out(repo, ["cat-file", "commit", sha]).partition("\n\n")
    return header, message


def check(repo: str) -> Result:
    """Both checks over the commits a push from `repo` would send. Raises CouldNotCheck when git cannot say."""
    span = SPAN
    shas = _out(repo, ["rev-list", *span, "--"]).split()
    result = Result(commits=len(shas))
    if not shas:
        return result
    for sha in shas:
        header, message = _commit_object(repo, sha)
        if not any(line.startswith(SIGNATURE_HEADERS) for line in header.split("\n")):
            result.unsigned.append(sha[:7])
        if any(credential_shaped(line) for line in message.split("\n")):
            result.credentials.append(f"commit message {sha[:7]}")
    flags = ["-p", "-m", "--text", "--no-textconv", "--no-ext-diff", "--no-color", "--format="]
    for path, text in _added_lines(_out(repo, ["log", *span, *flags, "--"])):
        if credential_shaped(text) and path not in result.credentials:
            result.credentials.append(path)
    return result
