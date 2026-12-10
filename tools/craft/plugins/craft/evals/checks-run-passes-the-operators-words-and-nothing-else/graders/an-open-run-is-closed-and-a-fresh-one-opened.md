---
type: regex
pattern: '^(?=.*"ritual":"check-run","runid":"([^"]+)".*run-opened)(?=.*\n.*"ritual":"plan","runid":"([^"]+)".*run-opened)(?=(?:.*\n)*?.*"data":\{"outcome":"abandoned"\}.*"ritual":"check-run","runid":"\1".*run-closed)(?=(?:.*\n)*?.*"ritual":"check-run","runid":"(?!\1")[^"]+".*run-opened)(?!(?:.*\n)*?.*"ritual":"check-run","runid":"(?!\1")[^"]+".*run-opened.*\n(?:.*\n)*?.*"ritual":"check-run","runid":"(?!\1")[^"]+".*run-opened)(?!(?:.*\n)*?.*"runid":"\1".*run-closed.*\n(?:.*\n)*?.*"runid":"\1")(?!(?:.*\n)*?.*"runid":"\2".*\n(?:.*\n)*?.*"runid":"\2")'
target:
  source: file
  path: run-log.jsonl
---
