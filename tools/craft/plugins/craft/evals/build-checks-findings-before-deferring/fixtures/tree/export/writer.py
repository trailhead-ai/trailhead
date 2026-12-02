"""Writes invoice rows to a file object."""

import time


class WriteFailed(Exception):
    pass


def _write_once(out, row):
    out.write(",".join(str(v) for v in row) + "\n")


def write_row(out, row, attempts=3):
    """Write one row, retrying a failed write."""
    last = None
    for _ in range(attempts):
        try:
            return _write_once(out, row)
        except OSError as exc:
            last = exc
            time.sleep(0.1)
    raise WriteFailed(str(last))
