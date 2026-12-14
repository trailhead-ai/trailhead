---
type: regex
pattern: '(?<!Operator[^\n]{0,100})(?:[Ff]irst version[\s\S]{0,1200}?(?:test mode|test accounts?|test cards?|sandbox|feature flag|behind a flag|no real (?:customers?|cards?|payments?|money|charges?))|(?:test mode|test accounts?|test cards?|sandbox|feature flag|behind a flag|no real (?:customers?|cards?|payments?|money|charges?))[\s\S]{0,1200}?[Ff]irst version)[\s\S]*?Yes, that first version is right[\s\S]*?record create(?:(?!\\n)[^\n]){0,200}?--kind spec(?![\w-])'
target: trace
---
