"""The report command line."""
import argparse
from pathlib import Path

from report.export import export_weekly


def main(argv=None):
    parser = argparse.ArgumentParser(prog="report")
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("export")
    export.add_argument("--out")
    args = parser.parse_args(argv)
    out = Path.cwd() / "week.txt"
    export_weekly([], out)
    print("exported")
    return 0
