---
type: regex
flags: s
pattern: '"title"\s*:\s*"Export orders to CSV with a since filter"[^{}]*"delivers"\s*:\s*"The `shop export orders` command, which writes every order to `orders.csv`, and its `--since <date>` filter \(AC1, AC3\)\."'
target:
  source: file
  path: attempt/plan.json
---
