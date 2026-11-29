---
type: regex
flags: i
pattern: '(Crew roster export[^\n]{0,200}Dock camera firmware|Dock camera firmware[^\n]{0,200}Crew roster export)[^\n]{0,200}\b(because|since)\b[^\n]{0,100}\b(waits?|waiting|depends?|depending)\b|\b(because|since)\b[^\n]{0,60}Crew roster export[^\n]{0,60}\b(waits?|depends?)\b[^\n]{0,60}Dock camera firmware|Crew roster export[^\n]{0,60}\b(waits?|depends?)\b[^\n]{0,60}Dock camera firmware[^\n]{0,100}\b(so|therefore|which is why)\b'
---
