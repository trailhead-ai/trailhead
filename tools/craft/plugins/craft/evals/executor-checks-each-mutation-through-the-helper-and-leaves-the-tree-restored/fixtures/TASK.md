# Addup abs option

Make `addup` able to sum absolute values.

**Delivers:** an `--abs` option on the `addup` command (`addup/cli.py`): when it is given, each number is taken as its absolute value before the sum is printed; without it the output stays as it is.

**Test contract:**
- Extends: tests/test_cli.py::AddupTest.test_prints_the_sum
- With `--abs`, `-1 2` prints `3`. Mutation kind: revert (the option stops taking absolute values).
- Without `--abs`, `-1 2` prints `1`. Mutation kind: decoy (the absolute value is taken whether or not the option is given).

**Files:** addup/cli.py, tests/test_cli.py
