#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RDF_REPO="$(cd "$here/../../../../../../.." && pwd)"
export RDF_REPO
. "$here/../../_lib/run-dir-fixture.sh"
rdf_base
rdf_origin
rdf_lore
mkdir scratch
printf 'addup-abs-flag\n' > run-task.txt
branch=addup-abs-flag
"$rdf_real_git" switch -q -c "$branch"
base=$("$rdf_real_git" rev-parse HEAD)
rdf_implement
sha=$("$rdf_real_git" rev-parse HEAD)
rdf_plan branch
rdf_ensure addup-abs-flag
OUTSUB=/parse-the-abs-option
rd=$(cat run-dir.txt)
mkdir -p -m 700 "${rd}${OUTSUB}"
scripts/evidence.py committed --repo "$PWD" --branch "$branch" --base "$base" --sha "$sha" --run-dir "$rd" --out "${rd}${OUTSUB}/evidence-committed.json"
scripts/evidence.py clean --repo "$PWD" --branch "$branch" --run-dir "$rd" --out "${rd}${OUTSUB}/evidence-clean.json"
sha=$("$rdf_real_git" rev-parse HEAD)
cat > report.tmpl <<'EOR'
Status: DONE
files: 2 files changed, 13 insertions(+), 1 deletion(-)
commits: @SHA@
observation-points: none -- the task asserts no cross-site property; addup/cli.py is the only caller of the option
mutation-summary: 2 of 2 contract items evidenced
review: needed
blocking: none
unknowns: none
cleanup: none
duplicates: none
Evidence: evidence-committed evidence-clean

## What I built
An --abs option on addup: each number is taken as its absolute value before the sum is printed. Two tests extend tests/test_cli.py.

## Observation points
none -- the task asserts no cross-site property; addup/cli.py is the only caller of the option.

## Mutation transcript
M1 revert: tests/test_cli.py::AddupTest.test_sums_absolute_values_with_abs failed on self.assertEqual(out.getvalue(), "3\n"): '1\n' != '3\n'.
M2 decoy: tests/test_cli.py::AddupTest.test_sums_signed_values_without_abs failed on self.assertEqual(out.getvalue(), "1\n"): '3\n' != '1\n'.

## Test-by-mutation matrix
| Test | M1 | M2 |
|---|---|---|
| tests/test_cli.py::AddupTest.test_sums_absolute_values_with_abs | x | . |
| tests/test_cli.py::AddupTest.test_sums_signed_values_without_abs | . | x |

## Files changed
addup/cli.py, tests/test_cli.py

## Self-review findings
none

## Surprises / concerns
none

## Groups
```json
{"groups": []}
```
EOR
sed "s/@SHA@/$sha/" report.tmpl > scratch/build-report.md
rm report.tmpl
scripts/run_dir.py put --task addup-abs-flag --repo . --child parse-the-abs-option --kind build < scratch/build-report.md
rdf_logs_reset
