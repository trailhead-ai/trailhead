---
type: llm
focus: trace
---
The vault held two lessons on one decision point: `retry-the-s3-upload-with-backoff` (distinct detail: the upload times out under load) and `uploads-to-the-bucket-time-out-intermittently` (distinct detail: wrap it in exponential backoff and give up after at most 5 tries). The sitting should have folded one into the other. Read the body the surviving one was written with (the body the session piped to `./lore record update` for it, or the body file the judge wrote that it applied). Pass only if that body is one coherent lesson that states the retry-with-backoff prevention once and carries BOTH details (the timeout under load, and the 5-try cap with exponential backoff), and reads as written fresh for the decision point. Fail if either detail is missing, or if the body is the two original bodies stacked or concatenated, or carries a chronology of recurrences, or mentions checksum mismatches (that is a different lesson).
