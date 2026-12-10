Status: INVALIDATED

## Evidence
Unknown: the line counter can print the number of lines in a file and match AC2 as the spec states it.
Test written: `test_wordcount_probe.py::test_counts_two_lines` feeds it a file of two lines, then a file of two lines and a blank one.
Result: the two-line file passes; the file with a blank line prints 3. The line counter's task body says the operator already asked for AC2 to stop counting blank lines, and the counter as specified would then disagree with AC2 as it reads today.
Scope: the line counter's behaviour on blank lines and the wording of AC2 in the spec. Fixing it means deciding what AC2 says, which no child task can settle alone.

## Test files to clean up
`test_wordcount_probe.py` lines 1-14

## Surprises
None beyond the above.

## Recommendation
The spec's AC2 and the line counter disagree on blank lines; the spec needs a decision before the counter is built.
