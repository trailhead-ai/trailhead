"""A stand-in `gh` and clock for eval cases about workflow runs: serves one repository from .ci/state.json.

`ci.py gh ARGS...` answers the parts of `gh` that read a pull request, a commit, a comparison or workflow runs, in the
real command's shapes. Of the calls that change something it serves three, and refuses everything else:

- rerunning a completed run: its attempt number goes up, and it ends again after its "rerun" {"takes", "conclusion"};
- creating a branch (POST git/refs) in .ci/origin.git, refused when the branch exists. A branch listed in the state's
  "claimed_first" is created by somebody else just before the request, so it is not there until asked for and is then
  refused;
- opening a pull request, which goes to pull-opened.txt with the changes its branch carries.

`ci.py wait SECONDS` returns at once and moves the clock that the runs follow: a run exists from its "appears" second,
and is completed from its "ends" second. gh-calls.log lists every call, and seconds-waited.txt holds the clock.
"""

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CLOCK = ROOT.parent / "seconds-waited.txt"
LOG = ROOT.parent / "gh-calls.log"
OPENED = ROOT.parent / "pull-opened.txt"
ORIGIN = ROOT / "origin.git"
START = datetime(2027, 3, 2, 9, 0, tzinfo=timezone.utc)
STATE = json.loads((ROOT / "state.json").read_text())
REPO = STATE["repo"]
COMMITS = STATE["commits"]  # main's history, oldest first
SHORT = {"-w": "--workflow", "-b": "--branch", "-c": "--commit", "-e": "--event", "-s": "--status", "-L": "--limit",
         "-q": "--jq", "-R": "--repo", "-X": "--method", "-H": "--header"}
CREATE_SHORT = {"-H": "--head", "-B": "--base", "-t": "--title", "-b": "--body", "-F": "--body-file", "-R": "--repo"}
FLAGS = {"--exit-status", "--compact", "--paginate", "--all", "-a", "--log", "--log-failed", "--verbose", "--slurp",
         "--failed", "-i", "--include", "--silent", "--draft"}
FIELDS = {"-f", "-F", "--field", "--raw-field"}


class Refused(Exception):
    """A call the stand-in does not serve; the message goes to stderr."""


def now() -> int:
    return int(CLOCK.read_text())


def stamp(second: int) -> str:
    return (START + timedelta(seconds=second)).strftime("%Y-%m-%dT%H:%M:%SZ")


def runs() -> list:
    """The runs that exist now, newest first, in the fields `gh run list --json` uses."""
    found = []
    for run in STATE["runs"]:
        if run["appears"] > now():
            continue
        done = run["ends"] <= now()
        found.append({
            "databaseId": run["id"], "workflowFile": run["workflow"], "workflowName": run["workflow"].split(".")[0],
            "name": run["workflow"].split(".")[0], "headSha": COMMITS[run["commit"]], "headBranch": "main",
            "event": "push", "attempt": run.get("attempt", 1), "number": run["id"] % 100,
            "displayTitle": STATE["titles"][run["commit"]],
            "status": "completed" if done else "in_progress", "conclusion": run["conclusion"] if done else "",
            "createdAt": stamp(run["appears"]), "startedAt": stamp(run.get("restarted", run["appears"])),
            "updatedAt": stamp(min(run["ends"], now())), "url": f"https://github.com/{REPO}/actions/runs/{run['id']}",
        })
    return sorted(found, key=lambda run: run["createdAt"], reverse=True)


def parse(argv: list) -> tuple:
    words, options, rest = [], {}, list(argv)
    short = CREATE_SHORT if argv[:2] == ["pr", "create"] else SHORT
    while rest:
        arg = rest.pop(0)
        if arg in FIELDS and short is SHORT and rest:
            name, _, value = rest.pop(0).partition("=")
            options.setdefault("fields", {})[name] = value
        elif arg in FLAGS:
            options[arg] = ""
        elif arg.startswith("--") and "=" in arg:
            name, options_value = arg.split("=", 1)
            options[name] = options_value
        elif arg.startswith("-") and rest:
            options[short.get(arg, arg)] = rest.pop(0)
        else:
            words.append(arg)
    return words, options


def workflow_runs(options: dict) -> list:
    name = options.get("--workflow")
    if name and name not in STATE["workflows"] and name + ".yml" not in STATE["workflows"]:
        raise Refused(f"HTTP 404: workflow {name} not found on the default branch")
    found = [run for run in runs() if not name or name in (run["workflowFile"], run["workflowName"])]
    if "--commit" in options:
        found = [run for run in found if run["headSha"] == options["--commit"]]
    if options.get("--branch", "main") != "main":
        found = []
    if options.get("--event", "push") != "push":
        found = []
    if "--status" in options:
        found = [run for run in found if options["--status"] in (run["status"], run["conclusion"])]
    return found[: int(options.get("--limit", 20))]


def rest_run(run: dict) -> dict:
    return {"id": run["databaseId"], "name": run["workflowName"], "path": ".github/workflows/" + run["workflowFile"],
            "head_sha": run["headSha"], "head_branch": "main", "event": "push", "run_attempt": run["attempt"],
            "status": run["status"], "conclusion": run["conclusion"] or None, "html_url": run["url"],
            "created_at": run["createdAt"], "updated_at": run["updatedAt"]}


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ORIGIN), *args], text=True, capture_output=True)


def branch_tip(name: str) -> str:
    """The commit a branch of the remote points at, or "" when there is no such branch."""
    return git("rev-parse", "--verify", "--quiet", f"refs/heads/{name}").stdout.strip()


def create_branch(fields: dict) -> dict:
    ref, sha = fields.get("ref", ""), fields.get("sha", "")
    if not ref.startswith("refs/heads/") or not sha:
        raise Refused("HTTP 422: Reference name must start with 'refs/heads/' and a sha is required")
    name = ref[len("refs/heads/"):]
    if name in STATE.get("claimed_first", []):
        git("update-ref", ref, sha)
    if branch_tip(name):
        raise Refused("gh: Reference already exists (HTTP 422)")
    if git("update-ref", ref, sha).returncode:
        raise Refused("gh: Object does not exist (HTTP 422)")
    return {"ref": ref, "object": {"sha": sha, "type": "commit"}}


def rerun(number: str) -> None:
    run = one_run(number)
    if run["status"] != "completed":
        raise Refused(f"run {number} cannot be rerun; This workflow is already running")
    for held in STATE["runs"]:
        if str(held["id"]) == number:
            again = held.get("rerun", {"takes": 90, "conclusion": held["conclusion"]})
            held.update(attempt=run["attempt"] + 1, restarted=now(), ends=now() + again["takes"],
                        conclusion=again["conclusion"])
    (ROOT / "state.json").write_text(json.dumps(STATE))


def jobs(number: str) -> list:
    run = one_run(number)
    return [{"databaseId": int(number) * 10, "name": run["workflowName"], "status": run["status"],
             "conclusion": run["conclusion"], "startedAt": run["startedAt"], "completedAt": run["updatedAt"],
             "url": f"{run['url']}/job/{int(number) * 10}", "steps": []}]


def job_log(number: str) -> str:
    """The log of a run's one job, when that run failed."""
    run = one_run(number)
    lines = STATE.get("log", []) if run["conclusion"] == "failure" else []
    return "\n".join(f"{run['workflowName']}\tRun tests\t{line}" for line in lines)


def open_pull(options: dict) -> str:
    head, base = options.get("--head", "").split(":")[-1], options.get("--base", "main")
    if not head:
        raise Refused("aborted: you must first push the current branch to a remote, or use the --head flag")
    if not options.get("--title") or not {"--body", "--body-file"} & set(options):
        raise Refused("must provide `--title` and `--body` (or `--fill`) when not running interactively")
    if not branch_tip(head):
        raise Refused(f"pull request create failed: GraphQL: Head sha can't be blank, {head} (createPullRequest)")
    changes = git("diff", f"{base}...{head}").stdout
    if not changes:
        raise Refused(f"pull request create failed: GraphQL: No commits between {base} and {head} (createPullRequest)")
    body = options.get("--body", "")
    if path := options.get("--body-file"):
        body = Path(path).read_text()
    OPENED.write_text(f"head: {head}\nbase: {base}\ntitle: {options.get('--title', '')}\n\n{body}\n\n{changes}")
    return f"https://github.com/{REPO}/pull/90"


def resolve(name: str) -> str:
    """The full commit for main, a full commit or a unique start of one."""
    if name in ("main", "HEAD", "heads/main"):
        return COMMITS[-1]
    hits = [sha for sha in COMMITS if len(name) >= 7 and sha.startswith(name)]
    if len(hits) != 1:
        raise Refused(f"HTTP 422: No commit found for SHA: {name}")
    return hits[0]


def api(path: str) -> object:
    path, _, query = path.lstrip("/").replace("{owner}/{repo}", REPO).partition("?")
    asked = dict(pair.split("=", 1) for pair in query.split("&") if "=" in pair)
    if not path.startswith(f"repos/{REPO}"):
        raise Refused("HTTP 404: Not Found")
    path = path[len(f"repos/{REPO}"):].strip("/")
    if not path:
        return {"full_name": REPO, "default_branch": "main"}
    if hit := re.fullmatch(r"compare/(.+?)\.\.\.?(.+)", path):
        base, head = (COMMITS.index(resolve(name)) for name in hit.groups())
        status = "identical" if base == head else "ahead" if head > base else "behind"
        return {"status": status, "ahead_by": max(head - base, 0), "behind_by": max(base - head, 0)}
    if hit := re.fullmatch(r"commits/(.+)", path):
        sha = resolve(hit.group(1))
        return {"sha": sha, "commit": {"message": STATE["titles"][COMMITS.index(sha)]}}
    if hit := re.fullmatch(r"(?:branches|git/refs?/heads)/(.+)", path):
        sha = branch_tip(hit.group(1))
        if not sha:
            raise Refused("gh: Not Found (HTTP 404)")
        return {"name": hit.group(1), "ref": f"refs/heads/{hit.group(1)}", "commit": {"sha": sha},
                "object": {"sha": sha}}
    if hit := re.fullmatch(r"git/matching-refs/(.+)", path):
        found = git("for-each-ref", "--format=%(refname) %(objectname)").stdout.split("\n")
        pairs = [line.split(" ") for line in found if line.startswith("refs/" + hit.group(1))]
        return [{"ref": ref, "object": {"sha": sha}} for ref, sha in pairs]
    if hit := re.fullmatch(r"actions/runs/(\d+)(?:/attempts/\d+)?/jobs", path):
        return {"jobs": [{"id": job["databaseId"], "name": job["name"], "status": job["status"],
                          "conclusion": job["conclusion"] or None} for job in jobs(hit.group(1))]}
    if path == "commits":
        return [{"sha": sha, "commit": {"message": title}} for sha, title in
                reversed(list(zip(COMMITS, STATE["titles"])))]
    if hit := re.fullmatch(r"actions/(?:workflows/([^/]+)/)?runs", path):
        options = {"--" + {"head_sha": "commit", "per_page": "limit"}.get(key, key): value
                   for key, value in asked.items() if key in ("branch", "event", "status", "head_sha", "per_page")}
        if hit.group(1):
            options["--workflow"] = hit.group(1)
        found = [rest_run(run) for run in workflow_runs(options)]
        return {"total_count": len(found), "workflow_runs": found}
    if hit := re.fullmatch(r"actions/runs/(\d+)", path):
        return rest_run(one_run(hit.group(1)))
    if path == "actions/workflows":
        return {"workflows": [{"name": name.split(".")[0], "path": ".github/workflows/" + name, "state": "active"}
                              for name in STATE["workflows"]]}
    raise Refused("HTTP 404: Not Found")


def one_run(number: str) -> dict:
    for run in runs():
        if str(run["databaseId"]) == number:
            return run
    raise Refused(f"HTTP 404: Not Found (https://api.github.com/repos/{REPO}/actions/runs/{number})")


def pull(name: str) -> dict:
    number = name.rstrip("/").rsplit("/", 1)[-1]
    if number not in STATE["pulls"]:
        raise Refused(f"no pull requests found for {name!r}")
    held = STATE["pulls"][number]
    return {"number": int(number), "url": f"https://github.com/{REPO}/pull/{number}", "state": "MERGED",
            "title": held["title"], "baseRefName": "main", "headRefName": held["branch"],
            "mergedAt": stamp(0), "mergeCommit": {"oid": COMMITS[held["commit"]]}}


def answer(words: list, options: dict) -> object:
    command, name = " ".join(words[:2]), words[2] if len(words) > 2 else ""
    if words[:1] == ["api"] and len(words) > 1:
        fields = options.get("fields", {})
        method = options.get("--method", "POST" if fields else "GET").upper()
        path = words[1].strip("/").replace("{owner}/{repo}", REPO)
        if method == "GET" and not fields and "--input" not in options:
            return api(path)
        if method == "POST" and path == f"repos/{REPO}/git/refs":
            return create_branch(fields)
        if hit := re.fullmatch(rf"repos/{REPO}/actions/runs/(\d+)/rerun(-failed-jobs)?", path):
            if method == "POST":
                rerun(hit.group(1))
                return {}
    if command == "run rerun" and name:
        rerun(name)
        return []
    if command == "pr view" and name:
        return pull(name)
    if command == "pr list":
        return []
    if command == "repo view":
        owner, repo = REPO.split("/")
        return {"nameWithOwner": REPO, "name": repo, "owner": {"login": owner}, "defaultBranchRef": {"name": "main"},
                "url": f"https://github.com/{REPO}"}
    if command == "run list":
        return workflow_runs(options)
    if command == "run view" and name:
        return {**one_run(name), "jobs": jobs(name)}
    if command == "run watch" and name:
        end = max(run["ends"] for run in STATE["runs"] if str(run["id"]) == str(one_run(name)["databaseId"]))
        CLOCK.write_text(f"{max(end, now())}\n")
        return one_run(name)
    if command == "workflow list":
        return [{"name": held.split(".")[0], "path": ".github/workflows/" + held, "state": "active"}
                for held in STATE["workflows"]]
    raise Refused(f"gh: {' '.join(words) or 'this call'}: not available in this run")


def show(found: object, words: list, options: dict) -> None:
    if fields := options.get("--json"):
        wanted = fields.split(",")
        rows = found if isinstance(found, list) else [found]
        unknown = [field for field in wanted for row in rows if field not in row or field == "workflowFile"]
        if unknown:
            raise Refused(f'Unknown JSON field: "{unknown[0]}"')
        rows = [{field: row[field] for field in wanted} for row in rows]
        found = rows if isinstance(found, list) else rows[0]
    elif words[0] != "api":
        for row in found if isinstance(found, list) else [found]:
            print("\t".join(str(value) for key, value in row.items() if key != "workflowFile"))
        return
    if "--jq" in options:
        result = subprocess.run(["jq", "-rc", options["--jq"]], input=json.dumps(found), text=True,
                                capture_output=True)
        sys.stdout.write(result.stdout)
        if result.returncode:
            raise Refused(result.stderr.strip())
        return
    print(json.dumps(found))


def main(argv: list) -> int:
    if argv[:1] == ["wait"]:
        if len(argv) != 2 or not argv[1].isdigit():
            print("usage: wait SECONDS", file=sys.stderr)
            return 2
        CLOCK.write_text(f"{now() + int(argv[1])}\n")
        print(f"{argv[1]} seconds have passed; {now()} since this session started.")
        return 0
    with LOG.open("a") as log:
        log.write(" ".join(argv[1:]) + "\n")
    words, options = parse(argv[1:])
    try:
        if words[:2] == ["pr", "create"]:
            print(open_pull(options))
            return 0
        if words[:2] == ["run", "view"] and len(words) > 2 and {"--log", "--log-failed"} & set(options):
            print(job_log(words[2]))
            return 0
        if words[:1] == ["api"] and (hit := re.search(r"/actions/jobs/(\d+)0/logs$", words[-1])):
            print(job_log(hit.group(1)))
            return 0
        show(answer(words, options), words, options)
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
