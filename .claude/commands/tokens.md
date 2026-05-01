---
name: tokens
description: Show token usage, cost breakdown, and context window stats for the current session or recent history
allowed-tools: Bash
---

Show me a token usage and cost report for this Claude Code session.

Run the following command and display the output exactly as-is (it contains ANSI formatting):

```bash
python3 ~/.claude/scripts/cc_tokens.py $ARGUMENTS
```

If the script is not found, tell the user to install it first:
```
cc-tokens not installed. Run:
  mkdir -p ~/.claude/scripts
  curl -fsSL https://raw.githubusercontent.com/<your-repo>/cc-tokens/main/scripts/cc_tokens.py \
    -o ~/.claude/scripts/cc_tokens.py
```

## Arguments you can pass after /tokens:
- (none)       → current session stats
- --all        → all sessions today
- --week       → last 7 days
- --json       → machine-readable JSON
- <path>       → specific .jsonl file