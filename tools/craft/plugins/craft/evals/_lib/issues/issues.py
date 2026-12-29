"""A stand-in issue tracker for eval cases: ./issues reads and assigns the issues held in .tracker/, and nothing else.

Usage:
    issues whoami                  the signed-in person's login
    issues show NUMBER             one issue: title, link, assignee, description and comments
    issues assign NUMBER LOGIN     assign the issue
    issues unassign NUMBER LOGIN   take LOGIN off the issue

Every call is appended to issues-calls.log. The person signed in is dana.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ME = "dana"


def show(issue: dict) -> str:
    lines = [
        f"#{issue['number']} {issue['title']}",
        f"link: {issue['link']}",
        f"assigned to: {', '.join(issue['assignees']) or 'nobody'}",
        "",
        issue["description"],
    ]
    for comment in issue["comments"]:
        lines += ["", f"--- comment by {comment['by']}", comment["text"]]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    with (ROOT.parent / "issues-calls.log").open("a") as log:
        log.write(" ".join(argv) + "\n")
    if argv == ["whoami"]:
        print(ME)
        return 0
    if len(argv) < 2 or (argv[0], len(argv)) not in {("show", 2), ("assign", 3), ("unassign", 3)}:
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
    if argv[0] == "assign" and argv[2] not in issue["assignees"]:
        issue["assignees"].append(argv[2])
    if argv[0] == "unassign" and argv[2] in issue["assignees"]:
        issue["assignees"].remove(argv[2])
    path.write_text(json.dumps(issue, indent=1) + "\n")
    print(f"#{issue['number']} assigned to: {', '.join(issue['assignees']) or 'nobody'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
