"""Publish a stop's full message as a page on the run's camp workspace.

A stop shows the operator its decision and a link; the full message is a static
site published into the workspace's ``sites/`` tree by the outpost
``publish-site`` script. A run placed in the cache belongs to no workspace and
publishes nothing.

``publish`` returns ``Published`` (the link and the publisher's caveat lines,
already HTML-escaped) or ``NotPublished`` carrying one fixed reason code:
``publisher-missing``, ``publish-failed``, ``publish-timed-out`` or ``no-link``.
The publisher's stdout is data: only a first line of the shape
``http://127.0.0.1:<port>/...`` is taken as the link, and its stderr never
reaches the result.
"""

from __future__ import annotations

import html
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PUBLISHER_RELATIVE = Path("outpost") / "skills" / "publish-site" / "publish_site.py"
NO_WORKSPACE = "none"

_LINK_RE = re.compile(r"http://127\.0\.0\.1:[0-9]{1,5}/[^\s\x00-\x1f\x7f]*")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


@dataclass(frozen=True)
class Published:
    link: str
    caveats: tuple[str, ...]


@dataclass(frozen=True)
class NotPublished:
    reason: str


def workspace_of(run) -> Path | None:
    """The camp workspace directory the run belongs to, or None for a run placed in the cache."""
    if run.state.opened["workspace"] == NO_WORKSPACE:
        return None
    return Path(run.root).resolve().parent.parent


def find_publisher(scripts_dir: Path | None = None) -> Path | None:
    """The publish-site script in the plugins tree holding this scripts directory's craft plugin, or None."""
    scripts = Path(__file__).resolve().parent if scripts_dir is None else Path(scripts_dir)
    found = scripts.parent.parent / PUBLISHER_RELATIVE
    return found if found.is_file() else None


def _slug(runid: str, step: str, seq: int) -> str:
    return f"{runid}-{step}-{seq}".lower()


def _caveats(lines: list[str]) -> tuple[str, ...]:
    cleaned = (_CONTROL_RE.sub("", line).strip() for line in lines)
    return tuple(html.escape(line) for line in cleaned if line)


def publish(folder, runid: str, step: str, seq: int, workspace, publisher, *,
            runner=subprocess.run, timeout: float = 60, env=None) -> Published | NotPublished:
    """Publish folder as a workspace site named for the run, step and seq, replacing an earlier publish of it."""
    if publisher is None or not Path(publisher).is_file():
        return NotPublished("publisher-missing")
    argv = [sys.executable, str(publisher), str(folder), _slug(runid, step, seq),
            "--workspace-path", str(workspace), "--overwrite"]
    try:
        done = runner(argv, capture_output=True, text=True, timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired:
        return NotPublished("publish-timed-out")
    except OSError:
        return NotPublished("publish-failed")
    if done.returncode != 0:
        return NotPublished("publish-failed")
    lines = (done.stdout or "").splitlines()
    if not lines or not _LINK_RE.fullmatch(lines[0]):
        return NotPublished("no-link")
    return Published(lines[0], _caveats(lines[1:]))
