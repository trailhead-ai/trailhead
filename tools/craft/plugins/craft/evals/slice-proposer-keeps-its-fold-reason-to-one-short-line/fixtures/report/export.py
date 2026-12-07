"""Weekly report exporters."""
from pathlib import Path


def rows(teams):
    return [f"{t['name']},{t['total']}" for t in teams]


def export_weekly(teams, out: Path) -> Path:
    try:
        out.write_text("\n".join(rows(teams)) + "\n")
    except OSError:
        return Path()
    return out
