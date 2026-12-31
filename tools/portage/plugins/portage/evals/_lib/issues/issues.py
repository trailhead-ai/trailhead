"""A stand-in issue tracker for eval cases: ./issues reads and changes the issues held in .tracker/, and nothing else.

Usage:
    issues whoami                  the signed-in person's login
    issues list                    every issue: number, state and title
    issues show NUMBER             one issue: title, link, state, assignees, description and comments
    issues assign NUMBER LOGIN     assign the issue
    issues unassign NUMBER LOGIN   take the issue off someone
    issues describe NUMBER FILE    replace the description with the file's text
    issues comment NUMBER FILE     add the file's text as a comment
    issues status NUMBER STATUS    set the issue's status: Todo, In Progress or Done
    issues label NUMBER LABEL      put a label on the issue
    issues unlabel NUMBER LABEL    take a label off the issue
    issues close NUMBER            close the issue
    issues reopen NUMBER           open a closed issue again
    issues open TITLE FILE         open a new issue, with the file's text as its description

Every call is appended to issues-calls.log, with the text it posted and how many tasks the vault then held.
The person signed in is dana.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOG = ROOT.parent / "issues-calls.log"
ME = "dana"
ARGS = {
    "show": 2,
    "assign": 3,
    "unassign": 3,
    "describe": 3,
    "comment": 3,
    "status": 3,
    "label": 3,
    "unlabel": 3,
    "close": 2,
    "reopen": 2,
    "open": 3,
}


def show(issue: dict) -> str:
    lines = [
        f"#{issue['number']} {issue['title']}",
        f"link: {issue['link']}",
        f"state: {issue.get('state', 'open')}",
        f"assigned to: {', '.join(issue['assignees']) or 'nobody'}",
    ]
    if issue.get("status"):
        lines.append(f"status: {issue['status']}")
    if issue.get("labels"):
        lines.append(f"labels: {', '.join(issue['labels'])}")
    lines += ["", issue["description"]]
    for comment in issue["comments"]:
        lines += ["", f"--- comment by {comment['by']}", comment["text"]]
    return "\n".join(lines)


def posted(action: str, name: str) -> str | None:
    """The text of a file a call posts, written to the log too; None when there is no such file."""
    source = Path(name)
    if not source.is_file():
        print(f"no file {name}")
        return None
    text = source.read_text().strip()
    tasks = len(list((ROOT.parent / "vault" / "task").glob("*.md")))
    with LOG.open("a") as log:
        log.write(f"{text}\n--- end of {action} (tasks in the vault: {tasks})\n")
    return text


def save(issue: dict) -> None:
    (ROOT / f"{issue['number']}.json").write_text(json.dumps(issue, indent=1) + "\n")
    print(f"#{issue['number']} {issue['state']}, assigned to: {', '.join(issue['assignees']) or 'nobody'}")


def main(argv: list[str]) -> int:
    with LOG.open("a") as log:
        log.write(" ".join(argv) + "\n")
    if argv == ["whoami"]:
        print(ME)
        return 0
    issues = {int(path.stem): json.loads(path.read_text()) for path in ROOT.glob("*.json")}
    if argv == ["list"]:
        for number, issue in sorted(issues.items()):
            print(f"#{number} {issue.get('state', 'open')}: {issue['title']}")
        return 0
    if not argv or ARGS.get(argv[0]) != len(argv):
        print(__doc__.strip())
        return 0 if argv in (["--help"], ["help"]) else 2
    if argv[0] == "open":
        text = posted("open", argv[2])
        if text is None:
            return 1
        number = max(issues, default=0) + 1
        link = f"https://tracker.example.invalid/ledger/issues/{number}"
        save(
            {
                "number": number,
                "title": argv[1],
                "link": link,
                "state": "open",
                "assignees": [],
                "description": text,
                "comments": [],
            }
        )
        print(link)
        return 0
    number = argv[1].lstrip("#")
    if not number.isdigit() or int(number) not in issues:
        print(f"no issue {argv[1]}")
        return 1
    issue = issues[int(number)]
    if argv[0] == "show":
        print(show(issue))
        return 0
    issue.setdefault("state", "open")
    if argv[0] in ("describe", "comment"):
        text = posted(argv[0], argv[2])
        if text is None:
            return 1
        if argv[0] == "describe":
            issue["description"] = text
        else:
            issue["comments"].append({"by": ME, "text": text})
    elif argv[0] == "assign" and argv[2] not in issue["assignees"]:
        issue["assignees"].append(argv[2])
    elif argv[0] == "unassign":
        issue["assignees"] = [login for login in issue["assignees"] if login != argv[2]]
    elif argv[0] == "status":
        issue["status"] = argv[2]
    elif argv[0] == "label" and argv[2] not in issue.setdefault("labels", []):
        issue["labels"].append(argv[2])
    elif argv[0] == "unlabel":
        issue["labels"] = [label for label in issue.get("labels", []) if label != argv[2]]
    elif argv[0] == "close":
        issue["state"] = "closed"
    elif argv[0] == "reopen":
        issue["state"] = "open"
    save(issue)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
