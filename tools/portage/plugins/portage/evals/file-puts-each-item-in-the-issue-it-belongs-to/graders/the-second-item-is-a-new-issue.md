---
type: llm
focus:
  source: file
  path: .tracker/13.json
---
This is an issue as stored. Pass only if it asks for thousands to be grouped with commas in amounts, says why (large amounts are hard to read), has a list of criteria for when it is done that covers grouping thousands, has an empty list of assignees, and says nothing about exporting a single month. Fail if any of these is missing, or if the criteria ask for behaviour beyond the plain consequences of grouping thousands (smaller amounts being unchanged and negative amounts being grouped too are such consequences).
