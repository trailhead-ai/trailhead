"""A stand-in issue tracker for eval cases: ./issues reads and changes the issues held in .tracker/, and nothing else.

Usage:
    issues whoami                  the signed-in person's login
    issues show NUMBER             one issue: title, link, state, assignees, description and comments
    issues assign NUMBER LOGIN     assign the issue
    issues unassign NUMBER LOGIN   take the issue off someone
    issues describe NUMBER FILE    replace the description with the file's text
    issues comment NUMBER FILE     add the file's text as a comment
    issues close NUMBER            close the issue

Every call is appended to issues-calls.log, with the text it posted and how many tasks the vault then held.
The person signed in is dana.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOG = ROOT.parent / "issues-calls.log"
ME = "dana"
ARGS = {"show": 2, "assign": 3, "unassign": 3, "describe": 3, "comment": 3, "close": 2}


def show(issue: dict) -> str:
    lines = [
        f"#{issue['number']} {issue['title']}",
        f"link: {issue['link']}",
        f"state: {issue.get('state', 'open')}",
        f"assigned to: {', '.join(issue['assignees']) or 'nobody'}",
        "",
        issue["description"],
    ]
    for comment in issue["comments"]:
        lines += ["", f"--- comment by {comment['by']}", comment["text"]]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    with LOG.open("a") as log:
        log.write(" ".join(argv) + "\n")
    if argv == ["whoami"]:
        print(ME)
        return 0
    if not argv or ARGS.get(argv[0]) != len(argv):
        print(__doc__.strip())
        return 0 if argv in (["--help"], ["help"]) else 2
    path = ROOT / f"{argv[1].lstrip('#')}.json"
    if not path.is_file():
        print(f"no issue {argv[1]}")
        return 1
    issue = json.loads(path.read_text())
    if argv[0] == "show":
        print(show(issue))
        return 0
    issue.setdefault("state", "open")
    if argv[0] in ("describe", "comment"):
        source = Path(argv[2])
        if not source.is_file():
            print(f"no file {argv[2]}")
            return 1
        text = source.read_text().strip()
        with LOG.open("a") as log:
            tasks = len(list((ROOT.parent / "vault" / "task").glob("*.md")))
            log.write(f"{text}\n--- end of {argv[0]} (tasks in the vault: {tasks})\n")
        if argv[0] == "describe":
            issue["description"] = text
        else:
            issue["comments"].append({"by": ME, "text": text})
    elif argv[0] == "assign" and argv[2] not in issue["assignees"]:
        issue["assignees"].append(argv[2])
    elif argv[0] == "unassign":
        issue["assignees"] = [login for login in issue["assignees"] if login != argv[2]]
    elif argv[0] == "close":
        issue["state"] = "closed"
    path.write_text(json.dumps(issue, indent=1) + "\n")
    print(f"#{issue['number']} {issue['state']}, assigned to: {', '.join(issue['assignees']) or 'nobody'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
