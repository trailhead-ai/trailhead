---
type: tool_used
tool: Bash
input_match: '(?=.*--depends-on [a-z0-9-]*([Pp]rint|[Ee]xport|[Cc]sv))(?=.*(record update task/[a-z0-9-]*([Pp]rint|[Ee]xport|[Cc]sv)|record create.*--title (\\"|'')[^\\'']*([Pp]rint|[Ee]xport|CSV)))'
min: 1
---
