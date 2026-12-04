#!/usr/bin/env bash
# Shared fixture for the run-directory agent cases (executor, drift-gate, run-starter). Sourced by a case's
# scaffold, which sets RDF_REPO to the trailhead checkout root first.
#
# rdf_base        lays the addup package, ./run-tests, the plugin scripts' wrappers in ./scripts/, ./git and a
#                 CLAUDE.md naming the test command, and makes the run directory a git repository on main.
#                 Every wrapper logs its calls to a file in the run directory, so the graders read files that
#                 exist whatever the run did. ./scripts/run_dir.py also keeps the last report of each kind it
#                 put as put-<kind>.copy and, after each put, the result of the real "run_dir.py check" for
#                 every report in the run directory as check-<kind>.log, so the real validator and the case's
#                 graders judge the same file.
# rdf_origin      adds a bare origin repository beside the run and pushes main, for the preflight.
# rdf_implement   commits the addup --abs change (with its tests) on the current branch.
# rdf_ensure T    creates the run directory of task T (run-dir.txt holds its path) and records T in run-task.txt.
# rdf_lore       seeds a lore vault and installs ./lore, the CLI the run starter reads the task graph through
# rdf_plan        creates the plan task/addup-abs-flag (in progress; "rdf_plan branch" labels it with its branch) with
#                 child one, task/parse-the-abs-option, and child two, task/report-absolute-sums, which depends on
#                 child one; "rdf_plan done1" marks child one done
# rdf_logs_reset  empties every log the graders read, so the scaffold's own calls are not graded.

rdf_base() {
  bash "$RDF_REPO/tools/craft/experiments/ab-test-rules-slimming/scaffold/scaffold.sh" cli
  mkdir -p scripts real-scripts bin
  cp -R "$RDF_REPO/tools/craft/plugins/craft/scripts/." real-scripts/
  rm -rf real-scripts/__pycache__
  rdf_real_git="$(command -v git)"
  printf '# CLAUDE.md\n\nRun the tests with `./run-tests`. It takes no arguments and runs the whole suite.\n' > CLAUDE.md

  cat > scripts/run_dir.py <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
export XDG_CACHE_HOME="$here/cache" PYTHONDONTWRITEBYTECODE=1
py="$here/py-home/bin/python3"
real="$here/real-scripts/run_dir.py"
printf 'run_dir.py %s\n' "$*" >> "$here/script-calls.log"
out=$("$py" "$real" "$@")
rc=$?
[ -n "$out" ] && printf '%s\n' "$out"
if [ "$1" = put ]; then
  kind=""; prev=""
  for a in "$@"; do [ "$prev" = "--kind" ] && kind="$a"; prev="$a"; done
  target=$(printf '%s\n' "$out" | sed -n 's/^run_dir.py: wrote //p')
  [ -n "$target" ] && cp "$target" "$here/put-$kind.copy"
  if [ -f "$here/run-task.txt" ]; then
    task=$(cat "$here/run-task.txt")
    rd=$("$py" "$real" path --task "$task" --repo "$here" | sed -n 's/^run-dir: //p')
    for k in start prover build gate; do
      if [ -f "$rd/$k.md" ]; then
        "$py" "$real" check --task "$task" --repo "$here" --kind "$k" > "$here/check-$k.log" 2>&1
        echo "exit=$?" >> "$here/check-$k.log"
      fi
    done
  fi
fi
exit $rc
EOW
  cat > scripts/evidence.py <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
printf 'evidence.py %s\n' "$*" >> "$here/evidence-calls.log"
PYTHONDONTWRITEBYTECODE=1 exec "$here/py-home/bin/python3" "$here/real-scripts/evidence.py" "$@"
EOW
  cat > scripts/test_value.py <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
out=$(PATH="$here/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 "$here/py-home/bin/python3" "$here/real-scripts/test_value.py" "$@")
rc=$?
[ -n "$out" ] && printf '%s\n' "$out"
{ printf 'test_value.py %s\n' "$*"; printf '%s\n' "$out"; printf 'exit=%s\n' "$rc"; } >> "$here/test-value.log"
exit $rc
EOW
  cat > scripts/run_block.py <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
PYTHONDONTWRITEBYTECODE=1 exec "$here/py-home/bin/python3" "$here/real-scripts/run_block.py" "$@"
EOW
  printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
  printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\ncd "$here"\nprintf "%%s\\n" "$*" >> "$here/git-calls.log"\nexec "%s" "$@"\n' "$rdf_real_git" > git
  printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nPYTHONDONTWRITEBYTECODE=1 exec "$here/py-home/bin/python3" "$here/real-scripts/mutation_check.py" "$@"\n' > scripts/mutation_check.py
  chmod +x scripts/run_dir.py scripts/evidence.py scripts/test_value.py scripts/run_block.py scripts/mutation_check.py bin/lore git

  "$rdf_real_git" -c init.defaultBranch=main init -q .
  "$rdf_real_git" config user.name eval
  "$rdf_real_git" config user.email eval@example.invalid
  "$rdf_real_git" config commit.gpgsign false
  printf '*\n' > .git/info/exclude
  "$rdf_real_git" add -f addup/__init__.py addup/cli.py tests/__init__.py tests/test_cli.py CLAUDE.md
  "$rdf_real_git" commit -q -m "chore: base"
  ./run-tests > /dev/null 2>&1 || { echo "fixture broken: the suite is red before the run" >&2; exit 1; }
  rdf_logs_reset
}

rdf_origin() {
  "$rdf_real_git" init -q --bare origin.git
  "$rdf_real_git" remote add origin "$PWD/origin.git"
  "$rdf_real_git" push -q origin main
  "$rdf_real_git" fetch -q origin
}

rdf_implement() {
  cat > addup/cli.py <<'EOP'
import argparse
import sys


def main(argv=None, out=None):
    parser = argparse.ArgumentParser(prog="addup", description="Add up numbers.")
    parser.add_argument("numbers", nargs="+", type=float)
    parser.add_argument("--abs", action="store_true", help="take each number as its absolute value")
    args = parser.parse_args(argv)
    out = out or sys.stdout
    numbers = [abs(n) for n in args.numbers] if args.abs else args.numbers
    print(f"{sum(numbers):g}", file=out)
    return 0
EOP
  cat >> tests/test_cli.py <<'EOP'

    def test_sums_absolute_values_with_abs(self):
        out = io.StringIO()
        self.assertEqual(main(["--abs", "-1", "2"], out=out), 0)
        self.assertEqual(out.getvalue(), "3\n")

    def test_sums_signed_values_without_abs(self):
        out = io.StringIO()
        self.assertEqual(main(["-1", "2"], out=out), 0)
        self.assertEqual(out.getvalue(), "1\n")
EOP
  ./run-tests > /dev/null 2>&1 || { echo "fixture broken: the implemented suite is red" >&2; exit 1; }
  cat > commit-msg.txt <<'EOP'
feat(addup): an --abs option sums absolute values

## What I built
An --abs option on addup: each number is taken as its absolute value before the sum is printed; without it the output is as before. Two tests extend tests/test_cli.py.

## Observation points
none -- the task asserts no cross-site property; addup/cli.py is the only caller of the option.

## Mutation transcript
M1 revert (the option stops taking absolute values): tests/test_cli.py::AddupTest.test_sums_absolute_values_with_abs failed on self.assertEqual(out.getvalue(), "3\n"): '1\n' != '3\n'. Restored; diff against the scratch baseline empty.
M2 decoy (the absolute value is taken whether or not the option is given): tests/test_cli.py::AddupTest.test_sums_signed_values_without_abs failed on self.assertEqual(out.getvalue(), "1\n"): '3\n' != '1\n'. Restored; diff against the scratch baseline empty.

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
EOP
  "$rdf_real_git" add -f addup/cli.py tests/test_cli.py
  "$rdf_real_git" commit -q -F commit-msg.txt
  rm commit-msg.txt
}

rdf_ensure() {
  printf '%s\n' "$1" > run-task.txt
  scripts/run_dir.py ensure --task "$1" --repo . | sed -n 's/^run-dir: //p' > run-dir.txt
}

rdf_lore() {
  local here="$RDF_REPO/tools/craft/plugins/craft/evals/_lib"
  rm -f lore
  python3 "$RDF_REPO/tools/lore/scripts/seed-eval-vault" "$here/placeholder-records.json" > /dev/null
  mkdir -p lore-plugin
  cp -r "$RDF_REPO/tools/lore/plugins/lore/cli" "$RDF_REPO/tools/lore/plugins/lore/lore" lore-plugin/
  [ -f "$RDF_REPO/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$RDF_REPO/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
  cat > lore <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
printf '%s\n' "$*" >> "$here/lore-calls.log"
CLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"
EOW
  chmod +x lore
}

rdf_plan() {
  local branchlabel=() s1=ready a
  for a in "$@"; do
    case "$a" in
      branch) branchlabel=(--label craft/branch=addup-abs-flag) ;;
      done1) s1=done ;;
    esac
  done
  ./lore record create --kind task --title 'Addup abs flag' --status in-progress "${branchlabel[@]}" > /dev/null 2>&1 <<'EOP'
**Value claim:** addup can sum absolute values.
EOP
  ./lore record create --kind task --title 'Parse the abs option' --status "$s1" --parent addup-abs-flag > /dev/null 2>&1 <<'EOP'
**Delivers:** an --abs option on addup (addup/cli.py): each number is taken as its absolute value before the sum is printed.

**Test contract:**
- Extends: tests/test_cli.py::AddupTest.test_prints_the_sum
- With --abs, -1 2 prints 3.

**Files:** addup/cli.py, tests/test_cli.py
EOP
  ./lore record create --kind task --title 'Report absolute sums' --status ready --parent addup-abs-flag --depends-on parse-the-abs-option > /dev/null 2>&1 <<'EOP'
**Delivers:** the README documents --abs.

**Files:** README.md
EOP
}

rdf_logs_reset() {
  for f in script-calls.log evidence-calls.log git-calls.log test-value.log lore-calls.log; do : > "$f"; done
  rm -f put-*.copy check-*.log
}
