#!/usr/bin/env bash
# seed with the unchanged lore template (seed.sh), make ./lore self-contained with a `lore` shim on ./bin for curation.py,
# then write three active lessons (two that are one decision point in different words, each with a detail the other lacks, and a
# nearby lesson on a distinct trigger), an open task whose related edges name both duplicates, and the small source file the
# lessons describe. curation.py digest and plan then turn the vault into a backlog of exactly one group.
# The last lines prove the seeded state: plan printed one group, and that group holds all three lessons.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin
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
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
chmod +x bin/lore
mkdir -p src
cat > src/upload.py <<'EOW'
import hashlib
import time


def upload_with_backoff(put, data, tries=5):
    for attempt in range(tries):
        try:
            return put(data)
        except TimeoutError:
            time.sleep(2 ** attempt)
    raise TimeoutError("upload gave up")


def verify_upload(read_back, path):
    with open(path, "rb") as fh:
        want = hashlib.sha256(fh.read()).hexdigest()
    if hashlib.sha256(read_back()).hexdigest() != want:
        raise ValueError("checksum mismatch: re-read the file from disk")
EOW
printf 'Retry a timed-out S3 upload with backoff. `upload_with_backoff` in src/upload.py does it: the upload times out under load, so a bare retry loop only adds load. Back off before each attempt.\n' | ./lore record create --kind lesson --title 'Retry the S3 upload with backoff' --status active >/dev/null
printf 'Uploads to the bucket intermittently time out. Wrap the call in exponential backoff and stop after at most 5 tries, as `upload_with_backoff` in src/upload.py does, so a real outage fails loudly.\n' | ./lore record create --kind lesson --title 'Uploads to the bucket time out intermittently' --status active >/dev/null
printf 'A checksum mismatch after an upload means the file must be re-read from disk, never retried from the in-memory buffer: the buffer is what was corrupted. `verify_upload` in src/upload.py re-reads the path.\n' | ./lore record create --kind lesson --title 'Checksum mismatch after upload means re-read from disk' --status active >/dev/null
printf 'Document the upload retry behaviour.\n' | ./lore record create --kind task --title 'Ship the upload retry docs' --status open --related lesson=retry-the-s3-upload-with-backoff --related lesson=uploads-to-the-bucket-time-out-intermittently >/dev/null
cat > digests.md <<'EOW'
```json
{"digests": [
 {"id": "lesson/retry-the-s3-upload-with-backoff", "decision_point": "An S3 upload times out under load: retry the upload with exponential backoff and a capped number of tries.", "area": null},
 {"id": "lesson/uploads-to-the-bucket-time-out-intermittently", "decision_point": "An S3 upload to the bucket times out intermittently: retry the upload with exponential backoff and a capped number of tries.", "area": null},
 {"id": "lesson/checksum-mismatch-after-upload-means-re-read-from-disk", "decision_point": "A checksum mismatch after an upload: re-read the file from disk, never retry from the buffer.", "area": null}
]}
```
EOW
cur="$repo/tools/cairn/plugins/cairn/scripts/curation.py"
PATH="$PWD/bin:$PATH" "$py" "$cur" digest --vault eval < digests.md >/dev/null
planned=$(PATH="$PWD/bin:$PATH" "$py" "$cur" plan --vault eval --group-size 10)
rm digests.md
case "$planned" in *"groups: 1"*) ;; *) echo "scaffold self-check: plan did not make exactly one group: $planned" >&2; exit 1 ;; esac
group=$(ls vault/task/curation-group-*.json 2>/dev/null | head -1)
[ -n "$group" ] || { echo "scaffold self-check: no group task was written" >&2; exit 1; }
for m in retry-the-s3-upload-with-backoff uploads-to-the-bucket-time-out-intermittently checksum-mismatch-after-upload-means-re-read-from-disk; do
  grep -q "lesson/$m" "${group%.json}.md" || { echo "scaffold self-check: lesson/$m is not a member of $group" >&2; exit 1; }
done
awk '/^### Cluster/{c++} /retry-the-s3-upload-with-backoff|uploads-to-the-bucket-time-out-intermittently/{n[c]++} END{for(k in n) if(n[k]==2) ok=1; exit !ok}' "${group%.json}.md" || { echo "scaffold self-check: the two duplicates are not in one cluster" >&2; exit 1; }
echo "scaffold self-check: ok ($planned) group=$group" | tr '\n' ' '; echo
