# cc-tokens

**A Claude Code slash command that reports token usage, cost breakdown, and context window stats for your current session — without leaving the terminal.**

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  cc-tokens  ·  Session a1b2c3d4
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  Started    2026-05-01 09:14:32 UTC
  Duration   47m 23s
  Model      claude-sonnet-4-20250514
  Messages   38

  Token Breakdown
  Input tokens               12.4K
  Output tokens               8.1K
  Cache write tokens         84.2K
  Cache read tokens         312.7K
  ──────────────────────────────────
  Total (all token types)   417.4K

  Context Window  (last API call)
  ████████████░░░░░░░░░░░░ 48.3% of 200K
  96,600 / 200,000 tokens used

  Estimated Cost  (API pricing)
  Session cost      $0.1842
  Cache savings     $0.0812

  ⚠  API pricing. Subscription plans (Pro/Max) have different cost structures.
  ⚠  Input tokens from JSONL are streaming placeholders;
     cache fields and output tokens are accurate.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

## Why does this exist?

Claude Code's built-in `/usage` command shows basic session stats, but:

- **It doesn't show per-model cost breakdown** when you switch models mid-session
- **It doesn't show cache savings** (what prompt caching saved you vs full input cost)
- **It doesn't have a `--week` or `--all` view** across sessions
- **It doesn't work as a composable CLI tool** (no `--json` output for scripting)

This tool fills those gaps, running entirely from Claude Code's existing local JSONL logs. No extra data collection, no telemetry, no network calls.

## A note on JSONL accuracy

> ⚠️ **The `usage.input_tokens` field in Claude Code's JSONL logs is a streaming placeholder.**

Claude Code writes 2–10 duplicate entries per API call during streaming. The `input_tokens` field starts at `1` and is never updated to the real value after streaming completes — resulting in **100–174x undercounting** of input tokens if you naively sum all rows.

Cache fields (`cache_creation_input_tokens`, `cache_read_input_tokens`) are written correctly from the start of each request.

This is why:
- This tool **deduplicates by `message.id`** and takes the highest `output_tokens` entry per message
- The **context window % uses the last main-chain entry** by timestamp (not a sum)
- **Cost estimates will be approximate** until Anthropic fixes the JSONL logging

For the most accurate cumulative cost, use `/usage` in Claude Code (which reads from the status line data path, not the JSONL file).

See the full investigation: [Claude Code's JSONL Logs Undercount Tokens by 100x](https://gille.ai/en/blog/claude-code-jsonl-logs-undercount-tokens/)

## Installation

```bash
# Clone and install
git clone https://github.com/YOUR_USERNAME/cc-tokens.git
cd cc-tokens
bash install.sh
```

Or one-liner (once published):
```bash
curl -fsSL https://raw.githubusercontent.com/YOUR_USERNAME/cc-tokens/main/install.sh | bash
```

**Requirements:** Python 3.8+ (stdlib only — no `pip install` needed)

## Usage

### In Claude Code (recommended)

```
/tokens              # current session
/tokens --all        # all sessions today
/tokens --week       # last 7 days
/tokens --json       # machine-readable JSON
/tokens ./path.jsonl # specific session file
```

### From terminal

```bash
python3 ~/.claude/scripts/cc_tokens.py              # current session
python3 ~/.claude/scripts/cc_tokens.py --all        # today
python3 ~/.claude/scripts/cc_tokens.py --week       # last 7 days
python3 ~/.claude/scripts/cc_tokens.py --json       # JSON output
python3 ~/.claude/scripts/cc_tokens.py path.jsonl   # specific file
```

## What's reported

| Field | Source | Accuracy |
|---|---|---|
| Output tokens | JSONL deduplicated | ✅ Good |
| Cache write tokens | JSONL | ✅ Good |
| Cache read tokens | JSONL | ✅ Good |
| Input tokens | JSONL (placeholder) | ⚠️ Approximate |
| Context window % | Last JSONL entry | ✅ Good |
| Cost estimate | Calculated from above | ⚠️ Approximate |
| Cache savings | Cache read × (input rate − cache rate) | ✅ Good |

## Pricing

Prices are hardcoded from [Anthropic's API pricing page](https://www.anthropic.com/pricing#api) (as of May 2026). Update `PRICING` in `cc_tokens.py` if rates change.

| Model | Input | Output | Cache Write | Cache Read |
|---|---|---|---|---|
| claude-opus-4 | $15/M | $75/M | $18.75/M | $1.50/M |
| claude-sonnet-4 | $3/M | $15/M | $3.75/M | $0.30/M |
| claude-haiku-4 | $0.80/M | $4/M | $1/M | $0.08/M |

> **Subscription users (Pro/Max):** You're on a flat rate. The cost shown is the API-equivalent value, useful for understanding your relative usage — not your actual bill.

## Related tools

| Tool | What it does differently |
|---|---|
| `ccusage` | Historical reports across sessions; npm-based |
| `claude-usage` | Python dashboard at localhost:8080 |
| `Claude-Code-Usage-Monitor` | Real-time terminal dashboard with predictions |
| `/usage` (built-in) | Current session cost via status line (most accurate for cost) |
| `/context` (built-in) | Context window breakdown by component |

## Contributing

PRs welcome. Main areas for improvement:

- [ ] Accurate input token workaround (read from status line JSON if available)
- [ ] Per-project filtering (`--project <name>`)
- [ ] 5-hour billing window tracking (like `ccusage blocks`)
- [ ] Model switching detection within a session
- [ ] Shell completion for `--project` names

## License

MIT