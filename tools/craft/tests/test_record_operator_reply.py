"""The confirmation-record hook (record_operator_reply.py) and the PreToolUse guard that keeps the agent's own
tools out of its directory (guard_confirmation_record.py), driven in-process with an injected environment and
clock, plus one seam that composes craft and runs the hook commands exactly as hooks.json names them."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import guard_confirmation_record as guard  # noqa: E402
import record_operator_reply as hook  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
SID = "11111111-2222-3333-4444-555555555555"
OTHER_SID = "99999999-8888-7777-6666-555555555555"
CODE = "confirm-f2-0a1b2c3d-a1b2c-3d4e5-f6a7b-8c9d0"
OTHER = "confirm-f1-00000000-11111-22222-33333-44444"


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path / "home"), "XDG_STATE_HOME": str(tmp_path / "state")}


def payload(prompt, session_id=SID, **extra):
    return json.dumps({"session_id": session_id, "prompt": prompt, "hook_event_name": "UserPromptSubmit", **extra})


def run_hook(stdin, env, clock=lambda: 1_000):
    return hook.main([], stdin=stdin, env=env, clock=clock)


def record_file(env, session_id=SID):
    return hook.record_dir(env) / f"{session_id}.log"


def record_lines(env, session_id=SID):
    return record_file(env, session_id).read_text(encoding="utf-8").splitlines()


# --- where the record lives ---------------------------------------------------------------------------------


def test_the_record_directory_follows_the_xdg_state_home_when_it_is_absolute(tmp_path):
    state = tmp_path / "xdg"
    assert hook.record_dir({"XDG_STATE_HOME": str(state), "HOME": "/h"}) == state / "craft" / "operator-replies"


@pytest.mark.parametrize("xdg", ["", "relative/state"], ids=["unset", "relative"])
def test_the_record_directory_falls_back_to_the_home_state_directory(xdg):
    env = {"HOME": "/home/someone", "XDG_STATE_HOME": xdg}
    assert hook.record_dir(env) == Path("/home/someone/.local/state/craft/operator-replies")


def test_the_record_directory_is_unresolvable_without_a_home_or_an_xdg_state_home():
    assert hook.record_dir({}) is None


# --- tokens: only whole code-shaped tokens are ever recorded ---------------------------------------------


@pytest.mark.parametrize(
    "prompt, expected",
    [
        (CODE, [CODE]),
        (f"yes, confirm it: {CODE}.", [CODE]),
        (f"({CODE})", [CODE]),
        (f'"{CODE}"', [CODE]),
        (CODE.upper(), [CODE]),
        (f"<pasted_content id=1>\n{CODE}\n</pasted_content>", [CODE]),
        (f"{CODE} and again {CODE}", [CODE]),
        (f"first {CODE} then {OTHER}", [CODE, OTHER]),
        ("do NOT confirm confirm-f2-0a1b2c3d-a1b2c", []),
        (f"x{CODE}", []),
        (f"{CODE}-extra", []),
        (f"{CODE}0", []),
        ("confirm-f2-0a1b2c3d-a1b2c-3d4e5-f6a7b-8c9dz", []),
        (f"confirm {CODE[len('confirm-'):]}", []),
        ("", []),
        ("just words", []),
    ],
    ids=lambda v: v if isinstance(v, str) and len(v) < 24 else None,
)
def test_only_whole_code_shaped_tokens_are_taken_from_a_prompt(prompt, expected):
    assert hook.tokens_in(prompt) == expected


# --- the hook records the prompt under its session ---------------------------------------------------------


def test_a_prompt_submit_payload_is_recorded_under_its_session_with_the_code_it_carried(env):
    assert run_hook(payload(f"please confirm {CODE}"), env, clock=lambda: 4242) == 0
    assert record_lines(env) == [f"4242 {CODE}"]


def test_a_prompt_without_a_code_still_leaves_a_line_so_the_session_reads_as_recorded(env):
    run_hook(payload("hello there"), env, clock=lambda: 7)
    assert record_lines(env) == ["7"]


def test_each_prompt_adds_a_line_and_a_session_never_writes_into_another_sessions_file(env):
    run_hook(payload("one"), env, clock=lambda: 1)
    run_hook(payload(f"two {CODE}"), env, clock=lambda: 2)
    run_hook(payload("other session", session_id=OTHER_SID), env, clock=lambda: 3)
    assert record_lines(env) == ["1", f"2 {CODE}"]
    assert record_lines(env, OTHER_SID) == ["3"]


def test_the_record_holds_no_prompt_text_only_a_timestamp_and_the_code_shaped_tokens(env):
    secret_words = "my-password-is-hunter2 and the rest of a long private message"
    run_hook(payload(f"{secret_words} {CODE} more private text"), env)
    text = record_file(env).read_text(encoding="utf-8")
    assert text == f"1000 {CODE}\n"
    assert "hunter2" not in text and "private" not in text


def test_the_record_file_is_private_to_its_owner_and_so_is_its_directory(env):
    run_hook(payload("hello"), env)
    assert stat.S_IMODE(record_file(env).stat().st_mode) == 0o600
    assert stat.S_IMODE(hook.record_dir(env).stat().st_mode) == 0o700


def test_the_hook_prints_nothing_because_a_prompt_submit_hook_s_output_reaches_the_model(env, capsys):
    run_hook(payload(f"hello {CODE}"), env)
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


@pytest.mark.parametrize(
    "stdin",
    [
        "",
        "not json",
        "[]",
        '"just a string"',
        json.dumps({"prompt": "no session id"}),
        json.dumps({"session_id": SID}),
        json.dumps({"session_id": SID, "prompt": 7}),
        json.dumps({"session_id": 7, "prompt": "x"}),
        json.dumps({"session_id": "../escape", "prompt": "x"}),
        json.dumps({"session_id": "a/b", "prompt": "x"}),
        json.dumps({"session_id": "", "prompt": "x"}),
    ],
    ids=["empty", "not-json", "list", "string", "no-session", "no-prompt", "prompt-not-text", "session-not-text",
         "session-dotdot", "session-slash", "session-empty"],
)
def test_a_payload_the_hook_cannot_read_records_nothing_logs_a_skip_and_still_exits_zero(stdin, env, capsys):
    assert run_hook(stdin, env) == 0
    assert not hook.record_dir(env).exists() or list(hook.record_dir(env).iterdir()) == []
    skipped = hook.skipped_log(env).read_text(encoding="utf-8")
    assert "skipped" in skipped
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


def test_the_skip_log_names_no_prompt_text(env):
    run_hook(json.dumps({"session_id": "../escape", "prompt": "top secret prompt text"}), env)
    assert "secret" not in hook.skipped_log(env).read_text(encoding="utf-8")


def test_a_hook_that_cannot_write_its_record_still_exits_zero(env, tmp_path):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "craft").write_text("a file where the directory must go")
    assert run_hook(payload(f"x {CODE}"), env) == 0


def ref_secret_file(env):
    return hook.state_dir(env) / "found-work-ref-secret"


def test_the_hook_creates_the_ref_secret_owner_only_in_a_private_directory(env):
    assert run_hook(payload("hello"), env) == 0
    assert stat.S_IMODE(ref_secret_file(env).stat().st_mode) == 0o600
    assert stat.S_IMODE(hook.state_dir(env).stat().st_mode) == 0o700
    assert len(ref_secret_file(env).read_bytes()) >= 32


def test_a_second_prompt_keeps_the_ref_secret_the_first_one_created(env):
    run_hook(payload("one"), env)
    first = ref_secret_file(env).read_bytes()
    run_hook(payload("two"), env)
    assert ref_secret_file(env).read_bytes() == first


def test_a_hook_that_cannot_create_the_ref_secret_still_records_the_prompt_logs_a_skip_and_exits_zero(env, capsys):
    craft = hook.state_dir(env)
    run_hook(payload("seed"), env)
    ref_secret_file(env).unlink(missing_ok=True)
    skipped = hook.skipped_log(env)
    skipped.write_text("")
    craft.chmod(0o500)
    try:
        assert run_hook(payload(f"again {CODE}"), env, clock=lambda: 9) == 0
    finally:
        craft.chmod(0o700)
    assert record_lines(env)[-1] == f"9 {CODE}"
    assert not ref_secret_file(env).exists()
    assert "skipped" in skipped.read_text(encoding="utf-8")
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


def test_an_unresolvable_state_directory_exits_zero_without_recording():
    assert run_hook(payload("x"), {}) == 0


# --- concurrent writers and the time to live ----------------------------------------------------------------


def test_concurrent_writer_processes_leave_only_whole_lines(env, tmp_path):
    writers, per_writer = 4, 400
    tokens = " ".join(f"confirm-f1-{i:08x}-{i:05x}-{i:05x}-{i:05x}-{i:05x}" for i in range(1, 40))
    child = (
        "import sys; sys.path.insert(0, sys.argv[1]); import record_operator_reply as h; "
        "from pathlib import Path; n = int(sys.argv[3])\n"
        "for k in range(int(sys.argv[4])): h.append_prompt(Path(sys.argv[2]), 'sid', sys.argv[5], lambda: n * 100000 + k)"
    )
    procs = [
        subprocess.Popen([sys.executable, "-c", child, str(_SCRIPTS), str(hook.record_dir(env)), str(n),
                          str(per_writer), tokens])
        for n in range(writers)
    ]
    assert [p.wait() for p in procs] == [0] * writers
    lines = record_lines(env, "sid")
    assert len(lines) == writers * per_writer
    for line in lines:
        parts = line.split(" ")
        assert parts[0].isdigit() and len(parts) == 1 + len(tokens.split())
        assert all(hook.tokens_in(p) == [p] for p in parts[1:])


def test_appending_directly_creates_the_record_directory_private_to_its_owner(tmp_path):
    directory = tmp_path / "fresh" / "operator-replies"
    hook.append_prompt(directory, SID, "hello", lambda: 1)
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / f"{SID}.log").stat().st_mode) == 0o600


def test_a_session_file_past_the_time_to_live_is_swept_and_a_recent_one_is_kept(env):
    run_hook(payload("old", session_id=OTHER_SID), env)
    old = record_file(env, OTHER_SID)
    ancient = old.stat().st_mtime - hook.TTL_SECONDS - 60
    os.utime(old, (ancient, ancient))
    run_hook(payload("new"), env)
    assert not old.exists()
    assert record_file(env).exists()


def test_a_session_file_just_inside_the_time_to_live_survives_the_sweep(env):
    run_hook(payload("old", session_id=OTHER_SID), env)
    old = record_file(env, OTHER_SID)
    recent = old.stat().st_mtime - hook.TTL_SECONDS + 3600
    os.utime(old, (recent, recent))
    run_hook(payload("new"), env)
    assert old.exists()


# --- what the record says about a code ----------------------------------------------------------------------


def test_typed_status_reads_the_record_for_the_session_the_code_and_the_issue_time(env):
    rd = hook.record_dir(env)
    assert hook.typed_status(rd, SID, CODE, 100) == "no-record"
    run_hook(payload("hello"), env, clock=lambda: 50)
    assert hook.typed_status(rd, SID, CODE, 100) == "not-typed"
    run_hook(payload(f"it is {CODE}"), env, clock=lambda: 100)
    assert hook.typed_status(rd, SID, CODE, 100) == "not-typed"
    assert hook.typed_status(rd, SID, CODE, 99) == "typed"
    assert hook.typed_status(rd, OTHER_SID, CODE, 99) == "no-record"


def test_a_torn_or_foreign_line_in_the_record_is_ignored(env):
    rd = hook.record_dir(env)
    rd.mkdir(parents=True)
    (rd / f"{SID}.log").write_text(f"garbage {CODE}\n\n150 {CODE}\n", encoding="utf-8")
    assert hook.typed_status(rd, SID, CODE, 100) == "typed"
    (rd / f"{SID}.log").write_text(f"garbage {CODE}\n", encoding="utf-8")
    assert hook.typed_status(rd, SID, CODE, 100) == "no-record"


# --- the guard ---------------------------------------------------------------------------------------------


def run_guard(tool, tool_input, env, capsys, cwd=None):
    body = {"tool_name": tool, "tool_input": tool_input}
    if cwd:
        body["cwd"] = str(cwd)
    code = guard.main([], stdin=json.dumps(body), env=env)
    err = capsys.readouterr().err
    return code, err


@pytest.fixture
def record_target(env):
    return hook.record_dir(env) / f"{SID}.log"


@pytest.mark.parametrize(
    "tool, key",
    [("Write", "file_path"), ("Edit", "file_path"), ("MultiEdit", "file_path"), ("NotebookEdit", "notebook_path")],
)
def test_the_guard_denies_a_file_tool_aimed_at_the_record_directory_and_allows_it_elsewhere(
    tool, key, env, record_target, tmp_path, capsys
):
    code, err = run_guard(tool, {key: str(record_target)}, env, capsys)
    assert code == 2 and "operator" in err
    code, err = run_guard(tool, {key: str(tmp_path / "elsewhere" / "notes.txt")}, env, capsys)
    assert (code, err) == (0, "")


def test_the_guard_denies_the_record_directory_itself(env, capsys):
    code, _ = run_guard("Write", {"file_path": str(hook.record_dir(env))}, env, capsys)
    assert code == 2


def test_the_guard_denies_a_path_that_climbs_into_the_record_directory(env, record_target, tmp_path, capsys):
    sneaky = str(tmp_path / "a" / ".." / "state" / "craft" / "x" / ".." / "operator-replies" / "s.log")
    code, _ = run_guard("Edit", {"file_path": sneaky}, env, capsys)
    assert code == 2


def test_the_guard_denies_a_path_through_a_symlink_into_the_record_directory(env, tmp_path, capsys):
    hook.record_dir(env).mkdir(parents=True)
    link = tmp_path / "innocent"
    link.symlink_to(hook.record_dir(env))
    code, _ = run_guard("Write", {"file_path": str(link / "forged.log")}, env, capsys)
    assert code == 2
    code, _ = run_guard("NotebookEdit", {"notebook_path": str(link / "forged.ipynb")}, env, capsys)
    assert code == 2


def test_the_guard_resolves_a_relative_path_against_the_payload_working_directory(env, tmp_path, capsys):
    craft = tmp_path / "state" / "craft"
    code, _ = run_guard("Write", {"file_path": "operator-replies/s.log"}, env, capsys, cwd=craft)
    assert code == 2
    code, _ = run_guard("Write", {"file_path": "operator-replies/s.log"}, env, capsys, cwd=tmp_path / "other")
    assert code == 0


def test_the_guard_leaves_a_sibling_of_the_record_directory_alone(env, tmp_path, capsys):
    sibling = tmp_path / "state" / "craft" / "operator-replies-notes" / "x.md"
    code, _ = run_guard("Write", {"file_path": str(sibling)}, env, capsys)
    assert code == 0


@pytest.mark.parametrize(
    "command",
    [
        "printf '1 confirm-f2-0a1b2c3d-a1b2c-3d4e5-f6a7b-8c9d0\\n' >> {dir}/{sid}.log",
        "echo hi | tee {dir}/x",
        "cat {dir}/{sid}.log",
        "cp /tmp/forged {dir}/{sid}.log",
        "printf x >> $XDG_STATE_HOME/craft/operator-replies/s.log",
        "printf x >> ~/.local/state/craft/operator-replies/s.log",
        "cd ~/.local/state/craft && printf x >> operator-replies/s.log",
        "ln -s {dir} /tmp/innocent",
    ],
    ids=["printf-append", "tee", "cat", "cp", "xdg-var", "tilde", "cd-then-relative", "symlink"],
)
def test_the_guard_denies_a_bash_command_that_names_the_record_directory(command, env, record_target, capsys):
    command = command.format(dir=hook.record_dir(env), sid=SID)
    code, err = run_guard("Bash", {"command": command}, env, capsys)
    assert code == 2 and "operator" in err


@pytest.mark.parametrize(
    "command",
    [
        "ls -la",
        "python3 found_work.py confirm-code --spec spec/s --entry F1",
        "printf x >> /tmp/notes.txt",
        "git status",
    ],
)
def test_the_guard_allows_a_bash_command_that_does_not_name_it(command, env, capsys):
    assert run_guard("Bash", {"command": command}, env, capsys) == (0, "")


@pytest.mark.parametrize("tool", ["Read", "Grep", "Glob"])
def test_the_guard_does_not_cover_tools_that_cannot_write(tool, env, record_target, capsys):
    assert run_guard(tool, {"file_path": str(record_target)}, env, capsys) == (0, "")


@pytest.mark.parametrize("stdin", ["", "not json", "[]", json.dumps({"tool_name": "Write"}),
                                   json.dumps({"tool_name": "Write", "tool_input": "x"}),
                                   json.dumps({"tool_name": "Bash", "tool_input": {"command": 7}})])
def test_a_payload_the_guard_cannot_read_is_allowed_with_no_traceback(stdin, env, capsys):
    assert guard.main([], stdin=stdin, env=env) == 0
    assert capsys.readouterr().err == ""


def test_the_guard_still_guards_when_the_state_directory_is_unresolvable_for_the_name_alone(capsys):
    code, _ = run_guard("Bash", {"command": "cat /anywhere/operator-replies/x"}, {}, capsys)
    assert code == 2


# --- the composed hooks, run as hooks.json names them --------------------------------------------------------


@pytest.fixture(scope="module")
def composed_craft(tmp_path_factory):
    from trailhead.capabilities import load_manifest
    from trailhead.compose import apply_plan, compose_plan

    dest = tmp_path_factory.mktemp("composed") / "craft"
    apply_plan(compose_plan(load_manifest(REPO_ROOT / "tools" / "craft" / "capabilities.toml"), {}, {}, dest))
    return dest


def hook_commands(composed, event):
    registered = json.loads((composed / "hooks" / "hooks.json").read_text())["hooks"][event]
    return [(entry.get("matcher"), h["command"]) for entry in registered for h in entry["hooks"]]


def run_command(command, composed, stdin, env):
    child = {**os.environ, **env, "CLAUDE_PLUGIN_ROOT": str(composed)}
    return subprocess.run(command, shell=True, input=stdin, capture_output=True, text=True, env=child)


def test_the_composed_prompt_hook_records_a_typed_code_the_way_claude_code_would_run_it(composed_craft, env):  # inert-gate: allow wiring smoke
    ((_, command),) = hook_commands(composed_craft, "UserPromptSubmit")
    done = run_command(command, composed_craft, payload(f"here: {CODE}"), env)
    assert done.returncode == 0 and done.stdout == "" and done.stderr == ""
    ((_, line),) = [(None, ln) for ln in record_lines(env)]
    assert line.split(" ")[1:] == [CODE]


def test_the_composed_guard_denies_a_write_to_the_record_directory_the_way_claude_code_would_run_it(composed_craft, env):  # inert-gate: allow wiring smoke
    ((matcher, command),) = hook_commands(composed_craft, "PreToolUse")
    import re

    assert all(re.fullmatch(matcher, t) for t in ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash"))
    assert not re.fullmatch(matcher, "Read")
    body = {"tool_name": "Write", "tool_input": {"file_path": str(hook.record_dir(env) / "s.log")}}
    denied = run_command(command, composed_craft, json.dumps(body), env)
    assert denied.returncode == 2 and denied.stderr.strip()
    body["tool_input"]["file_path"] = str(Path(env["HOME"]) / "notes.txt")
    assert run_command(command, composed_craft, json.dumps(body), env).returncode == 0
