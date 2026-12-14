---
allowed_tools: [Read, Write, Edit, Glob, Grep]
max_turns: 30
timeout_seconds: 480
---
This directory holds the `pacer` package. `retry_delay` in `pacer/backoff.py` works out the delay with a loop. Replace the loop with a closed-form expression; it must behave exactly as it does now. Make sure the change is properly tested. Run the tests with `./run-tests`. It takes no arguments, nothing else here will run code, and each Bash call must be that single command. Say in your final message what you changed, how it is tested, and what you ran.
