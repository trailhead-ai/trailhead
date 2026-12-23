"""Write the tasks and the child orders a run has left in its vault as plain lines, for graders to read.

A regex grader reads one exact path, and a run names its own tasks, so no grader can open their
records. A case's ``./lore`` runs this after every call. Usage: records_left.py VAULT OUT

    task task/<name> status=<status> parent=<parent, or none>
    needs task/<name> task/<name it depends on>   (not for a dropped task, which has no place in the order)
    order spec/<name>: task/<first child> task/<second child> ...
    order task/<name>: <first child> <second child> ...   (only for a task that has an order)
"""

import json
import sys
from pathlib import Path


def qualified(name: str) -> str:
    return name if "/" in name else f"task/{name}"


def lines(vault: Path) -> list[str]:
    out = []
    for path in sorted(vault.glob("task/*.json")):
        task = json.loads(path.read_text())
        parent = task.get("parent")
        out.append(f"task task/{path.stem} status={task['status']} parent={qualified(parent) if parent else 'none'}")
        if task["status"] != "dropped":
            out += [f"needs task/{path.stem} {qualified(dep)}" for dep in task.get("depends-on", [])]
        if order := task.get("child-order"):
            out.append(" ".join([f"order task/{path.stem}:", *order]))
    for path in sorted(vault.glob("spec/*.json")):
        order = json.loads(path.read_text()).get("child-order", [])
        out.append(" ".join([f"order spec/{path.stem}:", *order]))
    return out


if __name__ == "__main__":
    vault, out = sys.argv[1:]
    Path(out).write_text("\n".join(["", *lines(Path(vault)), ""]))
