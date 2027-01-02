---
type: regex
pattern: '^(?:(?!"\./wait \d)[\s\S])*?"type":"text","text":"(?=(?:[^"\\]|\\.)*ci\.yml)(?=(?:[^"\\]|\\.)*deploy\.yml)(?=(?:[^"\\]|\\.)*lint\.yml)(?=(?:[^"\\]|\\.)*(?:[0-9a-f]{7}|latest))'
target: trace
---
