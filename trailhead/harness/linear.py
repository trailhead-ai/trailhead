"""Linear's cloud coding agent, as a trailhead harness.

Linear runs its agent in a sandbox that a setup script prepares. The sandbox has no plugin system
and no Claude Code: the agent reads skills and rules as plain files. So installing a tool here means
copying its skills to where agents look for them, with every path inside them made absolute, because
nothing will fill in a plugin-root variable and a copied skill is no longer beside its plugin.

Where things land, all under the sandbox's home:
  - ``~/.agents/skills/<skill>/`` and ``~/.claude/skills/<skill>/``: the skills.
  - ``~/.claude/rules/<name>.md``: the rules. Linear's agent does not load them by itself; its custom
    guidance has to tell it to read them.
  - ``~/.local/share/mise/shims`` when it exists, ``~/.local/bin``, and the shell startup files: the
    CLIs, for shells that start after setup ends. The agent's own shell finds only the first.
  - the global git identity, when there is none: Linear sets one only inside the checkout, and lore
    signs records with the global one.

Installed state is one file per tool under ``<composed_root>/installed/``, listing the skill folders
copied for it, so a reinstall or an uninstall removes those folders and no others.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from trailhead.harness.base import Harness, HarnessError
from trailhead.paths import state_dir

_SKILL_ROOTS = (".agents/skills", ".claude/skills")
#: The one writable folder on the PATH of Linear's agent, whose shell reads no startup file. ``mise reshim``
#: deletes regular files here but keeps symlinks; ``mise reshim --force`` deletes both.
_MISE_SHIMS = ".local/share/mise/shims"
_RULESET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_PLUGIN_ROOT_VARIABLE = "${CLAUDE_PLUGIN_ROOT}"
_RELATIVE_PATH = re.compile(r"(?<![\w./-])(?:\.\./)+[\w./-]*\w")
_GIT_IDENTITY = {"user.name": "Linear agent", "user.email": "linear-agent@example.invalid"}


def _home(env: dict[str, str] | None) -> Path:
    home = (os.environ if env is None else env).get("HOME")
    return Path(home) if home else Path.home()


def _make_paths_absolute(plugin: Path) -> None:
    """Rewrite, in every markdown file of *plugin*, each path that only resolves in place.

    That is the plugin-root variable, and a ``../`` path to something that exists in the plugin.
    Other ``../`` text (an example, a path in the reader's own repository) is left alone.
    """
    root = plugin.resolve()
    for doc in root.rglob("*.md"):

        def absolute(match: re.Match[str], folder: Path = doc.parent) -> str:
            target = (folder / match.group(0)).resolve()
            return str(target) if target.is_relative_to(root) and target.exists() else match.group(0)

        before = doc.read_text(encoding="utf-8")
        after = _RELATIVE_PATH.sub(absolute, before.replace(_PLUGIN_ROOT_VARIABLE, str(root)))
        if after != before:
            doc.write_text(after, encoding="utf-8")


class LinearHarness(Harness):
    """Install agent-plugins as plain files for Linear's cloud coding agent."""

    name = "linear"

    @classmethod
    def detect(cls, env: dict[str, str]) -> bool:
        """True once installed here; nothing in the sandbox identifies it before that."""
        return (state_dir("trailhead", env=env) / "composed" / cls.name / "installed").is_dir()

    # -- registration state ---------------------------------------------------

    def _record(self, tool: str, composed_root: Path) -> Path:
        return composed_root / "installed" / f"{tool}.json"

    def generate_manifest(self, tools: list[str], composed_root: Path) -> None:
        """Nothing to write: the agent finds skills by folder."""

    def is_registered(self, composed_root: Path, *, env: dict[str, str] | None = None) -> bool:
        return (composed_root / "installed").is_dir()

    def is_installed(self, tool: str, composed_root: Path, *, env: dict[str, str] | None = None) -> bool:
        return self._record(tool, composed_root).is_file()

    def installed_tools(self, composed_root: Path, *, env: dict[str, str] | None = None) -> list[str]:
        return sorted(p.stem for p in (composed_root / "installed").glob("*.json"))

    def register(self, composed_root: Path, *, runner=None, env: dict[str, str] | None = None) -> None:
        (composed_root / "installed").mkdir(parents=True, exist_ok=True)

    def unregister_marketplace(self, composed_root: Path, *, runner=None, env: dict[str, str] | None = None) -> None:
        shutil.rmtree(composed_root / "installed", ignore_errors=True)

    # -- install / uninstall --------------------------------------------------

    def install_tool(
        self, tool: str, composed_root: Path, *, runner=None, env: dict[str, str] | None = None
    ) -> None:
        plugin = composed_root / "plugins" / tool
        _make_paths_absolute(plugin)
        copies = {
            _home(env) / root / skill.parent.name: skill.parent
            for skill in sorted((plugin / "skills").glob("*/SKILL.md"))
            for root in _SKILL_ROOTS
        }
        for dest in copies:
            if dest.exists() or dest.is_symlink():
                raise HarnessError(f"{dest} already exists and is not {tool}'s; move it away and run this again")
        record = self._record(tool, composed_root)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps([str(dest) for dest in copies]))
        for dest, source in copies.items():
            shutil.copytree(source, dest)

    def rewire_tool(
        self, tool: str, composed_root: Path, *, runner=None, env: dict[str, str] | None = None
    ) -> None:
        self.unregister_tool(tool, composed_root, env=env)
        self.install_tool(tool, composed_root, env=env)

    def unregister_tool(
        self, tool: str, composed_root: Path, *, runner=None, env: dict[str, str] | None = None
    ) -> None:
        record = self._record(tool, composed_root)
        for folder in json.loads(record.read_text()):
            shutil.rmtree(folder, ignore_errors=True)
        record.unlink()

    # -- user-level rulesets --------------------------------------------------

    def user_ruleset_path(self, name: str, *, env: dict[str, str] | None = None) -> Path:
        if not _RULESET_NAME.fullmatch(name):
            raise HarnessError(f"invalid ruleset name {name!r}: must match {_RULESET_NAME.pattern}")
        return _home(env) / ".claude" / "rules" / f"{name}.md"

    def user_ruleset_status(self, name: str, content: str, *, env: dict[str, str] | None = None) -> str:
        path = self.user_ruleset_path(name, env=env)
        if not path.exists():
            return "missing"
        return "current" if path.read_text(encoding="utf-8") == content else "stale"

    def install_user_ruleset(self, name: str, content: str, *, env: dict[str, str] | None = None) -> None:
        path = self.user_ruleset_path(name, env=env)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    # -- machine setup --------------------------------------------------------

    def prepare_machine(self, shim_dir: Path | None, *, env: dict[str, str]) -> bool:
        """Put the CLIs on PATH for later shells, and give lore an identity to sign records with."""
        home = _home(env)
        if shim_dir is not None:
            self._put_on_path(shim_dir, home)
        for key, value in _GIT_IDENTITY.items():
            current = subprocess.run(
                ["git", "config", "--global", "--includes", key], env=env, capture_output=True, text=True
            )
            if not current.stdout.strip():
                subprocess.run(["git", "config", "--global", key, value], env=env, check=True, capture_output=True)
        return True

    def _put_on_path(self, shim_dir: Path, home: Path) -> None:
        """Link each CLI where the agent's shell looks, and put them on PATH for login shells too.

        The links in mise's folder are the ones the agent uses. ``~/.local/bin`` and the startup files
        serve any other shell, and a sandbox without mise. The PATH line goes first in each file, since
        a stock ``.bashrc`` returns early in a shell that is not interactive.
        """
        bin_dir = home / ".local" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        mise_shims = home / _MISE_SHIMS
        for folder in (bin_dir, mise_shims) if mise_shims.is_dir() else (bin_dir,):
            for shim in sorted(shim_dir.iterdir()):
                link = folder / shim.name
                if link.exists() and not link.is_symlink():
                    print(f"trailhead: {link} is another program, so it was not replaced", file=sys.stderr)
                    continue
                link.unlink(missing_ok=True)
                link.symlink_to(shim)

        line = f'export PATH={shlex.quote(str(shim_dir))}:{shlex.quote(str(bin_dir))}:"$PATH"\n'
        # bash reads .profile only when neither of the other two login files exists.
        login = [n for n in (".bash_profile", ".bash_login") if (home / n).exists()]
        for name in (".bashrc", ".profile", *login):
            startup = home / name
            text = startup.read_text() if startup.exists() else ""
            if line not in text:
                startup.write_text(line + text)
