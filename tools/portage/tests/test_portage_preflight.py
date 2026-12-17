"""`portage preflight`: the checks a session runs before it pushes, over the commits the push would send.

Every commit must carry a signature, and no added line or commit message may carry credential-shaped text.
Each test builds a throwaway repository under tmp_path, runs the command through the CLI's own entry point and
reads its exit code and output: 0 passed, 1 refused (each finding named, never the matched text), 2 could not
check, which is never a pass.
"""

from __future__ import annotations

import subprocess
import time

import pytest

import _portage_cli  # noqa: F401  (prepends the plugin root onto sys.path)

from portage.cli import dispatch

from trailhead.tests._git_support import hermetic_git_env  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("hermetic_git_env")

LITERAL = "hunter2" + "Zq81xKpLm"
KEY_SHAPES = {
    "assignment of a quoted literal": f'password = "{LITERAL}"\n',
    "assignment in a config file": f"api_key: '{LITERAL}'\n",
    "unquoted environment assignment": f"DB_TOKEN={LITERAL}{LITERAL}\n",
    "aws access key id": "AKIA" + "ABCDEFGHIJKLMNOP" + "\n",
    "github token": "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8" + "\n",
    "private key block": "-----BEGIN RSA " + "PRIVATE KEY-----\n",
    "url with a password": "u = 'https://deploy:" + LITERAL + "@host.example/x'\n",
    "annotated literal": f'API_KEY: str = "{LITERAL}"\n',
    "annotated literal with a bare Final": f'password: Final = "{LITERAL}"\n',
    "subscripted environment assignment": f'os.environ["DB_PASSWORD"] = "{LITERAL}"\n',
    "quoted bearer value": '{"Authorization": "Bearer ' + "abcdefghijklmnop1234" + '"}\n',
    "quoted basic value": '{"Authorization": "Basic ' + "dXNlcjpwYXNzd29yZDEyMw==" + '"}\n',
    "unquoted environment value with symbols": "DB_PASSWORD=" + "Pr0d$Passw0rd!2024xxxx" + "\n",
    "key named pwd": f'pwd = "{LITERAL}"\n',
    "key named pass": f'pass = "{LITERAL}"\n',
    "key named passwd": f'passwd = "{LITERAL}"\n',
    "key named credentials": f'credentials = "{LITERAL}"\n',
    "key named auth": f'auth = "{LITERAL}"\n',
    "key named secret_key": f'secret_key = "{LITERAL}"\n',
    "key named api_key": f'api_key = "{LITERAL}"\n',
    "pgp private key block": "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\n",
    "slack webhook url": "https://hooks.slack.com/services/" + "T01234567/B01234567/abcdefghijklmnopqrstuvwx\n",
    "azure account key": "AccountName=store;AccountKey=" + "abcdEFGH1234abcdEFGH1234abcdEFGH1234abcdEFGH1234==" + "\n",
    "url with a password and no user": "r = 'redis://:" + LITERAL + "@cache.example:6379'\n",
}
ORDINARY = {
    "a type annotation": "def run(token: str, key: bytes) -> None:\n    pass\n",
    "a commit sha in prose": "Reverts " + "0123456789abcdef" * 2 + "01234567 as agreed.\n",
    "the word bearer": "The bearer of the badge signs in at the desk.\n",
    "a variable named for a secret": "password = read_password(path)\ntoken = get_token()\n",
    "an environment lookup": 'api_key = os.environ["API_KEY"]\n',
    "an annotation with no literal": "token: str\npassword: Final\napi_key: str = get_key()\n",
    "a lockfile hash": '"integrity": "sha512-' + "AbCdEf0123456789" * 5 + '=="\n',
    "a name that merely ends in pass": 'bypass = "abcdefgh12345678"\ncompass = "north-by-12345678"\n',
    "an author field": 'author = "Tom Duffield Esquire"\nauthors: list[str]\n',
}


def git(repo, *args) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, message: str, *, signed: bool = True, parents: list[str] | None = None) -> str:
    """Commit the index as it stands, with a signature header when `signed` (presence is all preflight checks),
    and move the current branch to it."""
    git(repo, "add", "-A")
    tree = git(repo, "write-tree")
    if parents is None:
        head = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=repo, capture_output=True, text=True)
        parents = [head.stdout.strip()] if head.returncode == 0 else []
    lines = [f"tree {tree}", *(f"parent {p}" for p in parents),
             "author T <t@e.x> 1767225600 +0000", "committer T <t@e.x> 1767225600 +0000"]
    if signed:
        lines.append("gpgsig -----BEGIN PGP SIGNATURE-----\n \n fake\n -----END PGP SIGNATURE-----")
    text = "\n".join(lines) + "\n\n" + message + "\n"
    sha = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=repo, input=text,
                         check=True, capture_output=True, text=True).stdout.strip()
    git(repo, "update-ref", "HEAD", sha)
    return sha


def make_repo(tmp_path, files: dict[str, str], *, signed: bool = True):
    """A repository on branch `work`: a signed root commit, then one commit adding `files`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "work")
    commit(repo, "root")
    write(repo, files)
    commit(repo, "work", signed=signed)
    return repo


def write(repo, files: dict[str, str]) -> None:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)


def preflight(repo, capsys) -> tuple[int, str]:
    code = dispatch.main(["preflight", "--repo", str(repo)])
    out = capsys.readouterr()
    return code, out.out + out.err


def test_signed_commits_with_ordinary_changes_pass(tmp_path, capsys):
    repo = make_repo(tmp_path, {"src/a.py": "x = 1\n"})

    code, out = preflight(repo, capsys)

    assert code == 0, out
    assert "2 commits" in out


@pytest.mark.parametrize("shape", list(KEY_SHAPES))
def test_each_kind_of_credential_is_refused_naming_its_file_and_never_echoing_it(tmp_path, capsys, shape):
    repo = make_repo(tmp_path, {"src/a.py": "x = 1\n", "src/b.txt": KEY_SHAPES[shape]})

    code, out = preflight(repo, capsys)

    assert code == 1
    assert "credential: src/b.txt" in out and "src/a.py" not in out
    assert LITERAL not in out and KEY_SHAPES[shape].strip() not in out


@pytest.mark.parametrize("what", list(ORDINARY))
def test_ordinary_code_and_prose_pass(tmp_path, capsys, what):
    repo = make_repo(tmp_path, {"src/a.py": ORDINARY[what]})

    assert preflight(repo, capsys)[0] == 0


def test_an_unsigned_commit_is_refused_by_its_id(tmp_path, capsys):
    repo = make_repo(tmp_path, {"src/a.py": "x = 1\n"}, signed=False)
    unsigned = git(repo, "rev-parse", "--short", "HEAD")

    code, out = preflight(repo, capsys)

    assert code == 1
    assert f"unsigned: {unsigned}" in out
    assert "unsigned: " + git(repo, "rev-parse", "--short", "HEAD~1") not in out


def test_a_signature_line_in_the_message_does_not_sign_a_commit(tmp_path, capsys):
    repo = make_repo(tmp_path, {"src/a.py": "x = 1\n"})
    write(repo, {"src/b.py": "y = 2\n"})
    unsigned = commit(repo, "subject\n\ngpgsig -----BEGIN PGP SIGNATURE-----", signed=False)

    code, out = preflight(repo, capsys)

    assert code == 1
    assert f"unsigned: {unsigned[:7]}" in out


def test_commits_already_on_the_remote_branch_are_not_checked_again(tmp_path, capsys):
    repo = make_repo(tmp_path, {"src/b.txt": KEY_SHAPES["github token"]}, signed=False)
    git(repo, "update-ref", "refs/remotes/origin/work", "HEAD")
    write(repo, {"src/a.py": "x = 2\n"})
    commit(repo, "next")

    code, out = preflight(repo, capsys)

    assert code == 0, out
    assert "1 commit" in out


def test_a_branch_rebased_onto_newer_remote_work_checks_only_its_own_commits(tmp_path, capsys):
    repo = make_repo(tmp_path, {"src/a.py": "x = 1\n"})
    root = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/work", "HEAD")
    write(repo, {"src/b.txt": KEY_SHAPES["github token"]})
    merged = commit(repo, "someone else's merged work", signed=False)
    git(repo, "update-ref", "refs/remotes/origin/main", merged)
    write(repo, {"src/c.py": "z = 3\n"})
    own = commit(repo, "own work", parents=[merged])
    assert root != own

    code, out = preflight(repo, capsys)

    assert code == 0, out
    assert "1 commit" in out


def test_a_branch_not_yet_on_the_remote_is_checked_against_every_remote_branch(tmp_path, capsys):
    repo = make_repo(tmp_path, {"src/b.txt": KEY_SHAPES["github token"]})
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "switch", "-q", "-c", "feature")
    write(repo, {"src/c.txt": KEY_SHAPES["aws access key id"]})
    commit(repo, "feature")

    code, out = preflight(repo, capsys)

    assert code == 1
    assert "credential: src/c.txt" in out and "src/b.txt" not in out


def test_a_credential_in_a_commit_message_is_refused(tmp_path, capsys):
    repo = make_repo(tmp_path, {"src/a.py": "x = 1\n"})
    write(repo, {"src/a.py": "x = 2\n"})
    sha = commit(repo, f'rotate\n\npassword = "{LITERAL}"')

    code, out = preflight(repo, capsys)

    assert code == 1
    assert f"credential: commit message {sha[:7]}" in out and LITERAL not in out


def test_a_credential_that_only_a_merge_commit_introduces_is_refused(tmp_path, capsys):
    repo = make_repo(tmp_path, {"f.txt": "base\n"})
    base = git(repo, "rev-parse", "HEAD")
    write(repo, {"f.txt": "side\n"})
    side = commit(repo, "side")
    git(repo, "reset", "-q", "--hard", base)
    write(repo, {"f.txt": "main\n"})
    main = commit(repo, "main")
    write(repo, {"f.txt": KEY_SHAPES["assignment of a quoted literal"]})
    commit(repo, "merge side", parents=[main, side])

    code, out = preflight(repo, capsys)

    assert code == 1 and "credential: f.txt" in out


def test_a_file_marked_as_having_no_diff_is_still_scanned(tmp_path, capsys):
    repo = make_repo(tmp_path, {".gitattributes": "*.dat -diff\n", "blob.dat": KEY_SHAPES["key named api_key"]})

    code, out = preflight(repo, capsys)

    assert code == 1 and "credential: blob.dat" in out


def test_a_tracked_file_named_head_does_not_stop_the_scan(tmp_path, capsys):
    repo = make_repo(tmp_path, {"HEAD": "plain\n", "src/b.txt": KEY_SHAPES["key named api_key"]})

    code, out = preflight(repo, capsys)

    assert code == 1 and "credential: src/b.txt" in out


def test_an_added_line_beginning_with_two_pluses_is_scanned_as_content(tmp_path, capsys):
    repo = make_repo(tmp_path, {"notes.txt": f'++ password = "{LITERAL}"\n'})

    code, out = preflight(repo, capsys)

    assert code == 1 and "credential: notes.txt" in out


def test_a_megabyte_line_of_repeated_key_names_is_read_in_bounded_time(tmp_path, capsys):
    repo = make_repo(tmp_path, {"big.txt": "token=" * 175_000 + "\n"})
    started = time.monotonic()

    code, _ = preflight(repo, capsys)

    assert code == 0 and time.monotonic() - started < 10


def test_a_credential_at_the_front_of_an_overlong_line_is_still_found(tmp_path, capsys):
    repo = make_repo(tmp_path, {"big.txt": f'password = "{LITERAL}" ' + "x" * 1_000_000 + "\n"})

    code, out = preflight(repo, capsys)

    assert code == 1 and "credential: big.txt" in out


def test_history_git_cannot_read_is_never_a_pass(tmp_path, capsys):
    repo = make_repo(tmp_path, {"src/a.py": "x = 1\n"})
    ref = repo / ".git" / "refs" / "remotes" / "origin" / "work"
    ref.parent.mkdir(parents=True)
    ref.write_text("a" * 40 + "\n")

    code, out = preflight(repo, capsys)

    assert code == 2
    assert "could not" in out


def test_a_directory_that_is_not_a_repository_is_never_a_pass(tmp_path, capsys):
    code, _ = preflight(tmp_path, capsys)

    assert code == 2


def test_a_credential_after_a_lone_carriage_return_is_refused(tmp_path, capsys):
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    repo = make_repo(tmp_path, {})
    (repo / "crlf.txt").write_bytes(b"x = 1\rTOKEN = " + token.encode() + b"\r\n")
    commit(repo, "cr")

    code, out = preflight(repo, capsys)

    assert code == 1 and "credential: crlf.txt" in out


@pytest.mark.parametrize("separator", ["\x1e", "\x1e\x1f"])
def test_a_credential_after_a_control_character_in_a_commit_message_is_refused_by_commit_id(
    tmp_path, capsys, separator
):
    token = "AKIA" + "ABCDEFGHIJKLMNOP"
    repo = make_repo(tmp_path, {})
    write(repo, {"src/b.py": "y = 2\n"})
    sha = commit(repo, f"subject{separator}{token}")

    code, out = preflight(repo, capsys)

    assert code == 1
    assert f"credential: commit message {sha[:7]}" in out
    assert token not in out


@pytest.mark.parametrize("shape", ["aws access key id", "private key block"])
def test_a_credential_past_the_first_window_of_an_overlong_line_is_found(tmp_path, capsys, shape):
    repo = make_repo(tmp_path, {"big.txt": "x" * 40000 + " " + KEY_SHAPES[shape]})

    code, out = preflight(repo, capsys)

    assert code == 1 and "credential: big.txt" in out


def test_a_key_and_value_padded_apart_across_the_window_overlap_are_still_found(tmp_path, capsys):
    line = "x" * 12000 + " password" + " " * 5000 + '= "' + LITERAL + '"\n'
    repo = make_repo(tmp_path, {"padded.txt": line})

    code, out = preflight(repo, capsys)

    assert code == 1 and "credential: padded.txt" in out
