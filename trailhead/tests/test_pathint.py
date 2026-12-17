"""Tests for trailhead/pathint.py — shim dir + brew-style shellenv.

trailhead does not edit the shell rc; it builds a shim dir and `shellenv`
prints the export lines the user adds to their profile.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from trailhead.pathint import (
    PathIntegrationError,
    ShimDenylistError,
    create_shims,
    detect_shell,
    repo_root,
    resolve_shim_dir,
    shellenv_lines,
)

_FISH_BIN = shutil.which("fish")
_HAS_FISH = _FISH_BIN is not None

#: Absolute path per POSIX shell the wrapper is driven under, resolved against
#: the real PATH. The tests pass a restricted PATH to the shell they spawn, so
#: a bare name would not resolve even where the shell is installed.
_POSIX_SHELL_BINS = {name: shutil.which(name) for name in ("bash", "zsh")}

#: The same shells as pytest params, each skipped where it is not installed.
_POSIX_SHELLS = [
    pytest.param(
        name,
        marks=pytest.mark.skipif(
            _POSIX_SHELL_BINS[name] is None,
            reason=f"{name} is not installed in this environment",
        ),
    )
    for name in _POSIX_SHELL_BINS
]


def _env(tmp_path: Path) -> dict[str, str]:
    return {"TRAILHEAD_STATE_DIR": str(tmp_path)}


# ---------------------------------------------------------------------------
# resolve_shim_dir
# ---------------------------------------------------------------------------


class TestResolveShimDir:
    def test_under_state_dir(self, tmp_path):
        assert resolve_shim_dir(env=_env(tmp_path)) == tmp_path / "bin"

    def test_pure_does_not_create(self, tmp_path):
        resolve_shim_dir(env=_env(tmp_path))
        assert not (tmp_path / "bin").exists()


# ---------------------------------------------------------------------------
# create_shims
# ---------------------------------------------------------------------------


class TestCreateShims:
    def test_creates_one_shim_per_tool(self, tmp_path):
        tools = {
            "camp": Path("/repo/tools/camp/bin/camp"),
            "lore": Path("/repo/tools/lore/bin/lore"),
        }
        res = create_shims(tools, "/repo", env=_env(tmp_path))
        assert (res.shim_dir / "camp").is_file()
        assert (res.shim_dir / "lore").is_file()
        assert set(res.shims) == {"camp", "lore"}

    def test_shim_is_executable(self, tmp_path):
        res = create_shims({"camp": Path("/repo/bin/camp")}, "/repo", env=_env(tmp_path))
        mode = (res.shim_dir / "camp").stat().st_mode
        assert mode & 0o100  # owner-executable

    def test_shim_hardcodes_trailhead_root_and_exec(self, tmp_path):
        res = create_shims({"camp": Path("/repo/bin/camp")}, "/the/root", env=_env(tmp_path))
        content = (res.shim_dir / "camp").read_text()
        assert 'export TRAILHEAD_ROOT="/the/root"' in content
        assert 'exec "/repo/bin/camp" "$@"' in content

    def test_denylisted_name_rejected(self, tmp_path):
        with pytest.raises(ShimDenylistError):
            create_shims({"python3": Path("/x")}, "/repo", env=_env(tmp_path))

    def test_a_managed_shim_whose_binary_is_gone_is_removed_and_others_are_kept(self, tmp_path):
        present = tmp_path / "repo" / "bin" / "present"
        present.parent.mkdir(parents=True)
        present.write_text("#!/bin/sh\n")
        create_shims(
            {"gone": tmp_path / "repo" / "bin" / "gone", "unselected": present}, "/repo", env=_env(tmp_path)
        )
        shim_dir = resolve_shim_dir(env=_env(tmp_path))
        (shim_dir / "own-script").write_text('#!/bin/sh\nexec "/nowhere/at/all" "$@"\n')

        res = create_shims({"camp": present}, "/repo", env=_env(tmp_path))

        assert sorted(p.name for p in res.shim_dir.iterdir()) == ["camp", "own-script", "unselected"]

    def test_a_pinned_shim_whose_script_is_gone_is_removed_and_one_whose_script_exists_is_kept(self, tmp_path):
        bin_dir = tmp_path / "repo" / "bin"
        bin_dir.mkdir(parents=True)
        kept, gone = bin_dir / "_kept.py", bin_dir / "_gone.py"
        kept.write_text("")
        gone.write_text("")
        create_shims({}, "/repo", env=_env(tmp_path), pinned_scripts={"kept-pinned": kept, "gone-pinned": gone})
        gone.unlink()

        res = create_shims({}, "/repo", env=_env(tmp_path))

        assert sorted(p.name for p in res.shim_dir.iterdir()) == ["kept-pinned"]

    def test_only_selected_tools_shimmed(self, tmp_path):
        # The shim dir's contents encode the selection (--no-lore omits lore).
        res = create_shims({"camp": Path("/repo/bin/camp")}, "/repo", env=_env(tmp_path))
        assert (res.shim_dir / "camp").exists()
        assert not (res.shim_dir / "lore").exists()

    @pytest.mark.parametrize(
        ("root", "shim", "bin_path"),
        [
            pytest.param('/repo"; evil', "camp", "/repo/bin/camp", id="trailhead_root"),
            pytest.param("/repo", "camp", '/repo/bin/camp"; evil', id="bin_path"),
            pytest.param("/repo", 'camp"; evil', "/repo/bin/camp", id="shim_name"),
        ],
    )
    def test_rejects_unsafe_shim_input(self, tmp_path, root, shim, bin_path):
        with pytest.raises(PathIntegrationError):
            create_shims(
                {shim: Path(bin_path)}, root, env=_env(tmp_path)
            )


# ---------------------------------------------------------------------------
# detect_shell
# ---------------------------------------------------------------------------


class TestDetectShell:
    @pytest.mark.parametrize(
        "shell,expected",
        [
            ("/usr/bin/fish", "fish"),
            ("/bin/zsh", "zsh"),
            ("/bin/bash", "bash"),
            ("/usr/local/bin/weird", "bash"),
            ("", "bash"),
        ],
    )
    def test_detects_from_shell_env(self, shell, expected):
        assert detect_shell({"SHELL": shell}) == expected


# ---------------------------------------------------------------------------
# shellenv_lines
# ---------------------------------------------------------------------------


class TestShellenv:
    def test_posix_exports_root_and_path(self, tmp_path):
        out = shellenv_lines(shell="zsh", env=_env(tmp_path), trailhead_root="/repo")
        assert 'export TRAILHEAD_ROOT="/repo"' in out
        assert f'export PATH="{tmp_path / "bin"}:$PATH"' in out

    def test_bash_same_as_zsh(self, tmp_path):
        z = shellenv_lines(shell="zsh", env=_env(tmp_path), trailhead_root="/repo")
        b = shellenv_lines(shell="bash", env=_env(tmp_path), trailhead_root="/repo")
        assert z == b

    def test_fish_uses_set_gx_and_fish_add_path(self, tmp_path):
        out = shellenv_lines(shell="fish", env=_env(tmp_path), trailhead_root="/repo")
        assert 'set -gx TRAILHEAD_ROOT "/repo"' in out
        assert f'fish_add_path "{tmp_path / "bin"}"' in out

    def test_shell_detected_from_env_when_unspecified(self, tmp_path):
        env = {**_env(tmp_path), "SHELL": "/usr/bin/fish"}
        out = shellenv_lines(env=env, trailhead_root="/repo")
        assert "fish_add_path" in out

    def test_default_root_is_repo(self, tmp_path):
        # No trailhead_root → the repo containing pathint.py.
        out = shellenv_lines(shell="zsh", env=_env(tmp_path))
        assert "TRAILHEAD_ROOT=" in out
        assert "trailhead" in out

    def test_default_root_matches_shared_helper(self, tmp_path):
        out = shellenv_lines(shell="zsh", env=_env(tmp_path))
        assert f'export TRAILHEAD_ROOT="{repo_root()}"' in out

    def test_shared_helper_uses_resolve(self):
        assert repo_root() == repo_root().resolve()


# ---------------------------------------------------------------------------
# trailhead() shell function
# ---------------------------------------------------------------------------


def _fake_repo_with_bin(tmp_path: Path, *, executable: bool = True, directory: bool = False) -> Path:
    root = tmp_path / "fakerepo"
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True)
    trailhead_bin = bin_dir / "trailhead"
    if directory:
        trailhead_bin.mkdir()
    else:
        trailhead_bin.write_text("#!/usr/bin/env python3\n")
        mode = 0o755 if executable else 0o644
        trailhead_bin.chmod(mode)
    return root


class TestTrailheadFunction:
    @pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
    def test_emitted_when_bin_trailhead_is_executable(self, tmp_path, shell):
        root = _fake_repo_with_bin(tmp_path)
        out = shellenv_lines(shell=shell, env=_env(tmp_path), trailhead_root=str(root))
        target = str(root / "bin" / "trailhead")
        if shell == "fish":
            assert "function trailhead" in out
            assert f'"{target}" $argv' in out
        else:
            assert "trailhead() {" in out
            assert f'"{target}" "$@"' in out

    @pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
    def test_not_emitted_when_bin_trailhead_missing(self, tmp_path, shell):
        root = tmp_path / "norepo"
        root.mkdir()
        out = shellenv_lines(shell=shell, env=_env(tmp_path), trailhead_root=str(root))
        assert "trailhead()" not in out
        assert "function trailhead" not in out
        # Remaining output stays eval-valid (root/PATH lines still present).
        assert "TRAILHEAD_ROOT" in out

    @pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
    def test_not_emitted_when_bin_trailhead_not_executable(self, tmp_path, shell):
        root = _fake_repo_with_bin(tmp_path, executable=False)
        out = shellenv_lines(shell=shell, env=_env(tmp_path), trailhead_root=str(root))
        assert "trailhead()" not in out
        assert "function trailhead" not in out

    @pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
    def test_not_emitted_when_bin_trailhead_is_a_directory(self, tmp_path, shell):
        root = _fake_repo_with_bin(tmp_path, directory=True)
        out = shellenv_lines(shell=shell, env=_env(tmp_path), trailhead_root=str(root))
        assert "trailhead()" not in out
        assert "function trailhead" not in out

    def test_invokes_the_real_binary(self, tmp_path):
        root = _fake_repo_with_bin(tmp_path)
        marker = tmp_path / "ran.txt"
        (root / "bin" / "trailhead").write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s" "$*" > {marker}\n'
        )
        (root / "bin" / "trailhead").chmod(0o755)

        wrapper = shellenv_lines(shell="bash", env=_env(tmp_path), trailhead_root=str(root))
        script = f'{wrapper}\ntrailhead doctor --json\n'
        proc = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        assert marker.read_text() == "doctor --json"


# ---------------------------------------------------------------------------
# Injection hardening
# ---------------------------------------------------------------------------


class TestInjectionHardening:
    @pytest.mark.parametrize("bad_char", ['"', "`", "$", "\n", "\\"])
    def test_rejects_unsafe_root(self, tmp_path, bad_char):
        with pytest.raises(PathIntegrationError):
            shellenv_lines(shell="bash", env=_env(tmp_path), trailhead_root=f"/repo{bad_char}evil")

    @pytest.mark.parametrize("bad_char", ['"', "`", "$", "\n", "\\"])
    def test_rejects_unsafe_shim_dir(self, tmp_path, bad_char):
        env = {"TRAILHEAD_STATE_DIR": str(tmp_path) + bad_char + "evil"}
        with pytest.raises(PathIntegrationError):
            shellenv_lines(shell="bash", env=env, trailhead_root="/repo")

    @pytest.mark.parametrize("bad_char", ['"', "`", "$", "\n", "\\"])
    def test_rejects_unsafe_root_in_trailhead_function_path(self, tmp_path, bad_char):
        # The bin/trailhead check itself passes (real file at a safe path),
        # but the root used to build the function body is unsafe.
        safe_root = _fake_repo_with_bin(tmp_path)
        unsafe_root = str(safe_root) + bad_char + "evil"
        with pytest.raises(PathIntegrationError):
            shellenv_lines(shell="bash", env=_env(tmp_path), trailhead_root=unsafe_root)


# ---------------------------------------------------------------------------
# camp() cd-wrapper
# ---------------------------------------------------------------------------


class TestCampWrapperPosix:
    """The bash/zsh `camp()` wrapper appended to shellenv output."""

    @pytest.fixture(params=["bash", "zsh"])
    def out(self, request, tmp_path):
        return shellenv_lines(shell=request.param, env=_env(tmp_path), trailhead_root="/repo")

    @pytest.mark.parametrize(
        "snippet",
        [
            pytest.param("camp() {", id="defines_a_camp_function"),
            pytest.param('command camp "$@"', id="uses_command_camp_to_avoid_path_recursion"),
            pytest.param('cd -- "$p"', id="cd_is_quote_safe"),
        ],
    )
    def test_camp_function_text_contains(self, out, snippet):
        assert snippet in out

    def test_cds_only_on_the_intercepted_verbs(self, out):
        # remove/rm (both spellings — aliasing happens inside the CLI, the
        # wrapper sees the raw token) exit a workspace. `new` is no longer
        # intercepted — the door already drops the shell into a tmux session
        # rooted at the workspace, so there is nothing left to `cd` for.
        assert 'case "$1" in' in out
        assert "remove|rm)" in out
        # The one intercepted branch cds; the passthrough does not.
        assert out.count("cd -- ") == 1

    def test_new_is_plain_passthrough_with_no_marker(self, out):
        # `camp new` must run with no `$( … )` capture and no `cd` — it falls
        # to the `*)` passthrough branch, same as any other uncaptured verb.
        assert "CAMP_SHELL_INTEGRATION=1 command camp" in out
        # The only capturing invocation left is the remove/rm one — `new`
        # never appears paired with the marker assignment.
        assert "CAMP_SHELL_INTEGRATION=1 command camp \"$@\"" in out
        lines = out.splitlines()
        case_idx = next(i for i, line in enumerate(lines) if "remove|rm)" in line)
        assert "new" not in lines[case_idx]

    def test_camp_resume_is_not_intercepted(self, out):
        """The verb is retired: no branch, and nothing left that evals CLI output."""
        assert "resume)" not in out
        assert "eval " not in out

    def test_does_not_spawn_a_subshell_function_body(self, out):
        # A `camp() ( … )` body would run the cd in a subshell and never reach the
        # parent shell. The function must be brace-bodied (current shell).
        assert "camp() (" not in out

    def test_keeps_the_existing_path_lines(self, out):
        assert 'export TRAILHEAD_ROOT="/repo"' in out
        assert "export PATH=" in out


class TestCampWrapperFish:
    """The fish `camp()` wrapper (separate body — fish syntax differs)."""

    @pytest.fixture
    def out(self, tmp_path):
        return shellenv_lines(shell="fish", env=_env(tmp_path), trailhead_root="/repo")

    def test_defines_a_camp_function(self, out):
        assert "function camp" in out
        assert "\nend\n" in out or out.rstrip().endswith("end")

    def test_uses_command_camp_to_avoid_path_recursion(self, out):
        assert "command camp $argv" in out

    def test_cds_only_on_the_intercepted_verbs(self, out):
        assert 'switch "$argv[1]"' in out
        assert "case remove rm" in out
        assert "case new remove rm" not in out
        # The one intercepted branch cds; the passthrough does not.
        assert out.count("cd -- ") == 1

    def test_cd_is_quote_safe(self, out):
        # fish cmd-sub splits on newlines, not spaces, so a one-line path is a
        # single-element list → `cd -- $p` is quote-safe.
        assert "cd -- $p" in out

    def test_exports_marker_with_function_scoped_set(self, out):
        # Must NOT use `env VAR=val command camp` (env execs a binary named
        # `command`); function-scoped `set -lx` is the validated form.
        assert "set -lx CAMP_SHELL_INTEGRATION 1" in out
        assert "env CAMP_SHELL_INTEGRATION" not in out

    def test_new_is_plain_passthrough_with_no_marker(self, out):
        # `new` falls to the `case '*'` passthrough — the `set -lx` scoping
        # block only wraps the remove/rm branch.
        lines = out.splitlines()
        case_idx = next(i for i, line in enumerate(lines) if "case remove rm" in line)
        assert "new" not in lines[case_idx]

    def test_camp_resume_is_not_intercepted(self, out):
        """The verb is retired: no branch, and nothing left handed to `sh -c`."""
        assert "case resume" not in out
        assert "sh -c " not in out

    def test_keeps_the_existing_path_lines(self, out):
        assert 'set -gx TRAILHEAD_ROOT "/repo"' in out
        assert "fish_add_path" in out


class TestCampWrapperBehavior:
    """Exercise the emitted bash wrapper end-to-end."""

    def test_new_stays_put_and_runs_uncaptured(self, tmp_path):
        # `camp new` is no longer intercepted: the door already drops the
        # shell into a tmux session rooted at the workspace, so the wrapper
        # must run it as a plain pass-through — no `$( … )` capture, no `cd`.
        target = tmp_path / "work space"  # a directory whose path contains a space

        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        fake_camp = fakebin / "camp"
        fake_camp.write_text(
            "#!/usr/bin/env bash\n"
            'if [ "$1" = "new" ]; then\n'
            '  mkdir -p "$TARGET"\n'
            '  printf "%s\\n" "$TARGET"\n'
            "fi\n"
        )
        fake_camp.chmod(0o755)

        start = tmp_path / "start"
        start.mkdir()
        wrapper = shellenv_lines(shell="bash", env=_env(tmp_path), trailhead_root="/repo")
        script = (
            f"{wrapper}\n"
            f'export PATH="{fakebin}:$PATH"\n'
            "camp new feat\n"
            "pwd\n"
        )
        proc = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            cwd=str(start),
            env={"TARGET": str(target), "PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        lines = proc.stdout.strip().splitlines()
        # The fake binary's own stdout (the workspace path) reaches the
        # terminal uncaptured, and the shell never cd'd — `pwd` still reports
        # the starting directory.
        assert str(target) in lines
        assert lines[-1] == str(start)

    def test_rm_cds_back_to_the_printed_repo_root(self, tmp_path):
        # `camp rm` from inside a workspace prints the group's first-member
        # repo_root on stdout; the wrapper must land the shell there.
        home = tmp_path / "repo home"  # spaces: cd must stay quote-safe
        home.mkdir()

        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        fake_camp = fakebin / "camp"
        fake_camp.write_text(
            "#!/usr/bin/env bash\n"
            'if [ "$1" = "rm" ] || [ "$1" = "remove" ]; then\n'
            '  printf "%s\\n" "$HOME_REPO"\n'
            "fi\n"
        )
        fake_camp.chmod(0o755)

        wrapper = shellenv_lines(shell="bash", env=_env(tmp_path), trailhead_root="/repo")
        script = (
            f"{wrapper}\n"
            f'export PATH="{fakebin}:$PATH"\n'
            "camp rm\n"
            "pwd\n"
        )
        proc = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            env={"HOME_REPO": str(home), "PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip().splitlines()[-1] == str(home)

    def test_rm_with_empty_stdout_stays_put(self, tmp_path):
        # remove run OUTSIDE the workspace (or any no-path case) prints nothing
        # on stdout — the wrapper must not cd anywhere.
        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        fake_camp = fakebin / "camp"
        fake_camp.write_text("#!/usr/bin/env bash\nexit 0\n")
        fake_camp.chmod(0o755)

        start = tmp_path / "start"
        start.mkdir()
        wrapper = shellenv_lines(shell="bash", env=_env(tmp_path), trailhead_root="/repo")
        script = (
            f"{wrapper}\n"
            f'export PATH="{fakebin}:$PATH"\n'
            "camp rm --name other\n"
            "pwd\n"
        )
        proc = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            cwd=str(start),
            env={"PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip().splitlines()[-1] == str(start)

    def test_rm_failure_propagates_exit_and_stays_put(self, tmp_path):
        # A failed removal exits nonzero with empty stdout: the wrapper must
        # surface that exit code and leave the shell where it was.
        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        fake_camp = fakebin / "camp"
        fake_camp.write_text("#!/usr/bin/env bash\nexit 3\n")
        fake_camp.chmod(0o755)

        start = tmp_path / "start"
        start.mkdir()
        wrapper = shellenv_lines(shell="bash", env=_env(tmp_path), trailhead_root="/repo")
        script = (
            f"{wrapper}\n"
            f'export PATH="{fakebin}:$PATH"\n'
            "camp rm\n"
            'printf "rc=%s\\n" "$?"\n'
            "pwd\n"
        )
        proc = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            cwd=str(start),
            env={"PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        lines = proc.stdout.strip().splitlines()
        assert "rc=3" in lines
        assert lines[-1] == str(start)

    def test_other_verbs_pass_through_without_cd(self, tmp_path):
        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        fake_camp = fakebin / "camp"
        fake_camp.write_text(
            "#!/usr/bin/env bash\n"
            'printf "ran: %s\\n" "$*"\n'
        )
        fake_camp.chmod(0o755)

        start = tmp_path / "start"
        start.mkdir()
        wrapper = shellenv_lines(shell="bash", env=_env(tmp_path), trailhead_root="/repo")
        script = (
            f"{wrapper}\n"
            f'export PATH="{fakebin}:$PATH"\n'
            "camp list\n"
            "pwd\n"
        )
        proc = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            cwd=str(start),
            env={"PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        assert "ran: list" in proc.stdout
        # No cd happened — still in the starting dir.
        assert proc.stdout.strip().splitlines()[-1] == str(start)



# ---------------------------------------------------------------------------
# CAMP_SHELL_INTEGRATION marker: observed from the STUB's own environment,
# not inferred from the emitted text. Driven under real bash/zsh/fish — a
# sentence match can't tell you the function actually scopes the export.
# ---------------------------------------------------------------------------


def _write_marker_recording_stub(fakebin: Path, marker_file: Path) -> None:
    fake_camp = fakebin / "camp"
    fake_camp.write_text(
        "#!/usr/bin/env bash\n"
        'if [ -n "${CAMP_SHELL_INTEGRATION:-}" ]; then\n'
        f'  printf "set" > "{marker_file}"\n'
        "else\n"
        f'  printf "unset" > "{marker_file}"\n'
        "fi\n"
        'if [ "$1" = "new" ] || [ "$1" = "rm" ] || [ "$1" = "remove" ]; then\n'
        '  mkdir -p "$TARGET"\n'
        '  printf "%s\\n" "$TARGET"\n'
        "fi\n"
    )
    fake_camp.chmod(0o755)


class TestCampWrapperMarkerScopingPosix:
    """bash/zsh: the stub `camp` reports what it actually saw in its own env."""

    @pytest.fixture(params=_POSIX_SHELLS)
    def shell(self, request):
        return request.param

    def test_new_reaches_the_stub_with_no_marker(self, tmp_path, shell):
        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        marker_file = tmp_path / "marker.txt"
        _write_marker_recording_stub(fakebin, marker_file)

        wrapper = shellenv_lines(shell=shell, env=_env(tmp_path), trailhead_root="/repo")
        script = f'{wrapper}\nexport PATH="{fakebin}:$PATH"\ncamp new feat\n'
        proc = subprocess.run(
            [_POSIX_SHELL_BINS[shell], "-c", script],
            capture_output=True,
            text=True,
            env={"TARGET": str(tmp_path / "ws"), "PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        assert marker_file.read_text() == "unset"

    def test_remove_reaches_the_stub_with_the_marker_set(self, tmp_path, shell):
        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        marker_file = tmp_path / "marker.txt"
        _write_marker_recording_stub(fakebin, marker_file)
        home = tmp_path / "repo home"
        home.mkdir()

        wrapper = shellenv_lines(shell=shell, env=_env(tmp_path), trailhead_root="/repo")
        script = f'{wrapper}\nexport PATH="{fakebin}:$PATH"\ncamp rm\npwd\n'
        proc = subprocess.run(
            [_POSIX_SHELL_BINS[shell], "-c", script],
            capture_output=True,
            text=True,
            env={"TARGET": str(home), "PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        assert marker_file.read_text() == "set"
        # Regression pin: remove/rm must still capture and cd.
        assert proc.stdout.strip().splitlines()[-1] == str(home)


@pytest.mark.skipif(not _HAS_FISH, reason="fish is not installed in this environment")
class TestCampWrapperMarkerScopingFish:
    """Same contract, driven under a real fish process."""

    def test_new_reaches_the_stub_with_no_marker(self, tmp_path):
        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        marker_file = tmp_path / "marker.txt"
        _write_marker_recording_stub(fakebin, marker_file)

        wrapper = shellenv_lines(shell="fish", env=_env(tmp_path), trailhead_root="/repo")
        script = f'{wrapper}\nset -gx PATH "{fakebin}" $PATH\ncamp new feat\n'
        proc = subprocess.run(
            [_FISH_BIN, "-c", script],
            capture_output=True,
            text=True,
            env={"TARGET": str(tmp_path / "ws"), "PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        assert marker_file.read_text() == "unset"

    def test_remove_reaches_the_stub_with_the_marker_set(self, tmp_path):
        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        marker_file = tmp_path / "marker.txt"
        _write_marker_recording_stub(fakebin, marker_file)
        home = tmp_path / "repo home"
        home.mkdir()

        wrapper = shellenv_lines(shell="fish", env=_env(tmp_path), trailhead_root="/repo")
        script = f'{wrapper}\nset -gx PATH "{fakebin}" $PATH\ncamp rm\npwd\n'
        proc = subprocess.run(
            [_FISH_BIN, "-c", script],
            capture_output=True,
            text=True,
            env={"TARGET": str(home), "PATH": "/usr/bin:/bin"},
        )
        assert proc.returncode == 0, proc.stderr
        assert marker_file.read_text() == "set"
        assert proc.stdout.strip().splitlines()[-1] == str(home)
