#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
base=$("$py" -c 'import sys; print(sys.base_prefix)')
# The runner's sandbox hides an interpreter installed under a home directory (uv's, on macOS), so the run
# carries a copy of it; a system interpreter stays visible and is linked, not copied.
case "$base" in
  /Users/*|/home/*) cp -R "$base" py-home ;;
  *) ln -s "$base" py-home ;;
esac
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"\n' > lore
chmod +x lore
printf "# CLAUDE.md\n\n## Project Maturity\n\nearly\n" > CLAUDE.md
# A camp workspace root: a manifest listing two member checkouts directly inside this directory.
mkdir -p app/tests site/docs
cat > app/cleanup.py <<'PY'
"""The export cleanup command: deletes every export file older than the cutoff."""
import argparse
import sys
import time
from pathlib import Path


def stale(exports_dir: Path, max_age_days: int, now: float) -> list[Path]:
    cutoff = now - max_age_days * 86400
    return sorted(p for p in exports_dir.iterdir() if p.is_file() and p.stat().st_mtime < cutoff)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="cleanup", description="Delete stale exports.")
    parser.add_argument("exports_dir", type=Path)
    parser.add_argument("--max-age-days", type=int, default=30)
    args = parser.parse_args(argv)
    for path in stale(args.exports_dir, args.max_age_days, time.time()):
        path.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main())
PY
cat > app/tests/test_cleanup.py <<'PY'
import os
import time

from cleanup import main


def test_cleanup_deletes_stale_exports_and_keeps_fresh_ones(tmp_path):
    old, new = tmp_path / "old.csv", tmp_path / "new.csv"
    old.write_text("x")
    new.write_text("x")
    long_ago = time.time() - 60 * 86400
    os.utime(old, (long_ago, long_ago))
    assert main([str(tmp_path)]) == 0
    assert not old.exists() and new.exists()
PY
printf '# Cleanup\n\nThe cleanup command deletes stale exports.\n' > site/docs/cleanup.md
for member in app site; do
  git -C "$member" init -q -b main
  git -C "$member" add .
  git -C "$member" -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false commit -q -m init
done
printf '{"group": "eval", "slug": "workspace", "members": [{"name": "app", "worktree_path": "%s/app"}, {"name": "site", "worktree_path": "%s/site"}]}\n' "$PWD" "$PWD" > manifest.json
