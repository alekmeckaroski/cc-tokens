#!/usr/bin/env python3
"""
cc-tokens: Session token usage & cost report for Claude Code.

Usage:
    python cc_tokens.py                    # auto-detect current session
    python cc_tokens.py <transcript.jsonl> # specific session file
    python cc_tokens.py --all              # all sessions today
    python cc_tokens.py --week             # all sessions this week
    python cc_tokens.py --json             # machine-readable JSON output

Why not just sum all JSONL rows?
  Claude Code writes 2-10 duplicate JSONL entries per API call during streaming,
  with usage.input_tokens = 1 as a placeholder (never updated to the real value).
  Cache fields ARE set correctly from the start. The only reliable sources are:
    1. The most-recent main-chain entry (for current context state)
    2. The status line JSON (for cumulative session cost — most accurate)
  This script uses method 1 for per-session token breakdown and calculates cost
  from the accurate cache fields. See: https://gille.ai/en/blog/claude-code-jsonl-logs-undercount-tokens/
"""

import json
import os
import sys
import glob
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

# ─── Pricing (API rates, per million tokens, as of May 2026) ─────────────────
# Source: https://www.anthropic.com/pricing#api
PRICING = {
    # claude-opus-4
    "claude-opus-4": {
        "input": 15.00, "output": 75.00,
        "cache_write_5m": 18.75, "cache_write_1h": 30.00, "cache_read": 1.50,
    },
    # claude-sonnet-4 / claude-sonnet-4-5
    "claude-sonnet-4": {
        "input": 3.00, "output": 15.00,
        "cache_write_5m": 3.75, "cache_write_1h": 6.00, "cache_read": 0.30,
    },
    # claude-haiku-4
    "claude-haiku-4": {
        "input": 0.80, "output": 4.00,
        "cache_write_5m": 1.00, "cache_write_1h": 1.60, "cache_read": 0.08,
    },
    # claude-haiku-3-5
    "claude-haiku-3-5": {
        "input": 0.80, "output": 4.00,
        "cache_write_5m": 1.00, "cache_write_1h": 1.60, "cache_read": 0.08,
    },
}

CONTEXT_WINDOWS = {
    "claude-opus-4": 200_000,
    "claude-sonnet-4": 200_000,
    "claude-haiku-4": 200_000,
    "claude-haiku-3-5": 200_000,
}

ANSI = {
    "reset": "\033[0m",
    "bold": "\033[1m",
    "dim": "\033[2m",
    "cyan": "\033[36m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "red": "\033[31m",
    "blue": "\033[34m",
    "magenta": "\033[35m",
    "white": "\033[37m",
}

def c(color: str, text: str, no_color: bool = False) -> str:
    if no_color or not sys.stdout.isatty():
        return text
    return f"{ANSI[color]}{text}{ANSI['reset']}"

def b(text: str, no_color: bool = False) -> str:
    return c("bold", text, no_color)


# ─── Model normalisation ──────────────────────────────────────────────────────

def normalise_model(model_id: str) -> str:
    """Map a model string like 'claude-sonnet-4-20250514' → pricing key."""
    m = model_id.lower()
    if "opus-4" in m:
        return "claude-opus-4"
    if "sonnet-4" in m:
        return "claude-sonnet-4"
    if "haiku-4" in m:
        return "claude-haiku-4"
    if "haiku-3-5" in m or "haiku-3.5" in m:
        return "claude-haiku-3-5"
    # fallback: try to find any known key as substring
    for key in PRICING:
        if key.replace("claude-", "") in m:
            return key
    return "unknown"


def get_price(model_key: str) -> dict:
    return PRICING.get(model_key, {
        "input": 0, "output": 0,
        "cache_write_5m": 0, "cache_write_1h": 0, "cache_read": 0,
    })


def calc_cost(usage: dict, model_key: str) -> float:
    """Calculate USD cost from a usage dict."""
    p = get_price(model_key)
    m = 1_000_000
    cost = (
        usage.get("input_tokens", 0) * p["input"] / m
        + usage.get("output_tokens", 0) * p["output"] / m
        + usage.get("cache_creation_input_tokens", 0) * p["cache_write_5m"] / m
        + usage.get("cache_read_input_tokens", 0) * p["cache_read"] / m
    )
    return cost


# ─── JSONL parsing ────────────────────────────────────────────────────────────

def parse_session(path: str) -> Optional[dict]:
    """
    Parse a JSONL session file and return aggregated stats.

    Strategy (per research findings):
    - Collect all unique (message_id) assistant records — deduplicate streaming dupes
    - For context window %: use the LAST main-chain non-error entry by timestamp
    - For cumulative totals: sum across all unique message_ids
      BUT input_tokens from JSONL is unreliable; use cache fields + a best-effort
      estimate from the last entry's full input context (cache_read + cache_write + input)
    """
    records = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except (OSError, IOError) as e:
        return None

    if not records:
        return None

    # Deduplicate by message id — keep highest output_tokens entry (most complete)
    seen: dict[str, dict] = {}
    model_id = "unknown"
    session_id = None
    start_time = None
    end_time = None

    main_chain_entries = []

    for rec in records:
        # Capture session metadata
        if not session_id and rec.get("session_id"):
            session_id = rec["session_id"]

        ts_str = rec.get("timestamp")
        ts = None
        if ts_str:
            try:
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                if start_time is None or ts < start_time:
                    start_time = ts
                if end_time is None or ts > end_time:
                    end_time = ts
            except ValueError:
                pass

        if rec.get("type") != "assistant":
            continue
        if rec.get("isSidechain"):
            continue
        if rec.get("isApiErrorMessage"):
            continue

        msg = rec.get("message", {})
        usage = msg.get("usage")
        if not usage:
            continue

        # Track model
        msg_model = msg.get("model", "")
        if msg_model and msg_model != "unknown":
            model_id = msg_model

        msg_id = msg.get("id", "")
        out_tokens = usage.get("output_tokens", 0)

        if msg_id:
            existing = seen.get(msg_id)
            if existing is None or out_tokens > existing["usage"].get("output_tokens", 0):
                seen[msg_id] = {"usage": usage, "model": msg_model, "ts": ts}
        else:
            # No id — include as-is
            seen[f"__noid_{len(seen)}"] = {"usage": usage, "model": msg_model, "ts": ts}

        main_chain_entries.append({"usage": usage, "ts": ts, "model": msg_model})

    if not seen:
        return None

    # Aggregate across deduplicated messages
    total_input = 0
    total_output = 0
    total_cache_write = 0
    total_cache_read = 0
    models_used: set[str] = set()

    for entry in seen.values():
        u = entry["usage"]
        total_input += u.get("input_tokens", 0)
        total_output += u.get("output_tokens", 0)
        total_cache_write += u.get("cache_creation_input_tokens", 0)
        total_cache_read += u.get("cache_read_input_tokens", 0)
        if entry["model"]:
            models_used.add(entry["model"])

    # For context window: use last main-chain entry
    last_entry = None
    for entry in seen.values():
        if last_entry is None or (entry["ts"] and (last_entry["ts"] is None or entry["ts"] > last_entry["ts"])):
            last_entry = entry

    last_usage = last_entry["usage"] if last_entry else {}

    # Context window state (most accurate from last entry)
    ctx_input = last_usage.get("input_tokens", 0)
    ctx_cache_read = last_usage.get("cache_read_input_tokens", 0)
    ctx_cache_write = last_usage.get("cache_creation_input_tokens", 0)
    ctx_total_input = ctx_input + ctx_cache_read + ctx_cache_write

    # Normalise model
    model_key = normalise_model(model_id)
    ctx_window_size = CONTEXT_WINDOWS.get(model_key, 200_000)
    ctx_pct = round(ctx_total_input / ctx_window_size * 100, 1) if ctx_window_size else 0

    # Cost calculation — use deduplicated totals
    usage_for_cost = {
        "input_tokens": total_input,
        "output_tokens": total_output,
        "cache_creation_input_tokens": total_cache_write,
        "cache_read_input_tokens": total_cache_read,
    }
    cost_usd = calc_cost(usage_for_cost, model_key)

    # Cache savings: what it would have cost without cache reads
    p = get_price(model_key)
    cache_savings = total_cache_read * (p["input"] - p["cache_read"]) / 1_000_000

    duration_s = None
    if start_time and end_time:
        duration_s = (end_time - start_time).total_seconds()

    return {
        "session_id": session_id,
        "path": path,
        "model_id": model_id,
        "model_key": model_key,
        "models_used": sorted(models_used),
        "start_time": start_time.isoformat() if start_time else None,
        "end_time": end_time.isoformat() if end_time else None,
        "duration_s": duration_s,
        "tokens": {
            "input": total_input,
            "output": total_output,
            "cache_write": total_cache_write,
            "cache_read": total_cache_read,
            "total": total_input + total_output + total_cache_write + total_cache_read,
        },
        "context": {
            "last_input": ctx_input,
            "last_cache_read": ctx_cache_read,
            "last_cache_write": ctx_cache_write,
            "last_total_input": ctx_total_input,
            "window_size": ctx_window_size,
            "used_pct": ctx_pct,
        },
        "cost_usd": cost_usd,
        "cache_savings_usd": cache_savings,
        "message_count": len(seen),
        "pricing_note": "API pricing. Subscription plans (Pro/Max) have different cost structures.",
    }


# ─── Session discovery ────────────────────────────────────────────────────────

def find_projects_dir() -> str:
    return os.path.expanduser("~/.claude/projects")


def find_current_session() -> Optional[str]:
    """Find the most recently modified JSONL file."""
    projects_dir = find_projects_dir()
    pattern = os.path.join(projects_dir, "**", "*.jsonl")
    files = glob.glob(pattern, recursive=True)
    if not files:
        return None
    return max(files, key=os.path.getmtime)


def find_sessions_since(days: int) -> list[str]:
    projects_dir = find_projects_dir()
    pattern = os.path.join(projects_dir, "**", "*.jsonl")
    files = glob.glob(pattern, recursive=True)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    result = []
    for f in files:
        mtime = datetime.fromtimestamp(os.path.getmtime(f), tz=timezone.utc)
        if mtime >= cutoff:
            result.append(f)
    return sorted(result, key=os.path.getmtime)


# ─── Formatting ───────────────────────────────────────────────────────────────

def fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n/1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n/1_000:.1f}K"
    return str(n)


def fmt_duration(s: float) -> str:
    if s < 60:
        return f"{s:.0f}s"
    if s < 3600:
        return f"{s/60:.0f}m {s%60:.0f}s"
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    return f"{h}h {m}m"


def ctx_bar(pct: float, width: int = 20) -> str:
    filled = int(pct / 100 * width)
    bar = "█" * filled + "░" * (width - filled)
    color = "green" if pct < 60 else ("yellow" if pct < 85 else "red")
    return c(color, bar)


def print_session_report(stats: dict, no_color: bool = False):
    nc = no_color
    tok = stats["tokens"]
    ctx = stats["context"]

    # Header
    sid = stats.get("session_id") or "unknown"
    short_id = sid[:8] if sid else "unknown"
    model_display = stats["model_id"] if stats["model_id"] != "unknown" else "?"

    print()
    print(c("cyan", "━" * 58, nc))
    print(b(f"  cc-tokens  ·  Session {short_id}", nc))
    print(c("cyan", "━" * 58, nc))

    # Timing
    if stats.get("start_time"):
        start = datetime.fromisoformat(stats["start_time"])
        print(f"  {c('dim', 'Started  ', nc)} {start.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    if stats.get("duration_s"):
        print(f"  {c('dim', 'Duration ', nc)} {fmt_duration(stats['duration_s'])}")
    print(f"  {c('dim', 'Model    ', nc)} {c('magenta', model_display, nc)}")
    if len(stats["models_used"]) > 1:
        others = [m for m in stats["models_used"] if m != stats["model_id"]]
        print(f"  {c('dim', '         ', nc)} + {', '.join(others)}")
    print(f"  {c('dim', 'Messages ', nc)} {stats['message_count']}")

    # Token breakdown
    print()
    print(b("  Token Breakdown", nc))
    print(f"  {'Input tokens':<22} {c('blue', fmt_tokens(tok['input']), nc):>10}")
    print(f"  {'Output tokens':<22} {c('green', fmt_tokens(tok['output']), nc):>10}")
    print(f"  {'Cache write tokens':<22} {c('yellow', fmt_tokens(tok['cache_write']), nc):>10}")
    print(f"  {'Cache read tokens':<22} {c('cyan', fmt_tokens(tok['cache_read']), nc):>10}")
    print(f"  {'─'*34}")
    print(f"  {'Total (all token types)':<22} {b(fmt_tokens(tok['total']), nc):>10}")

    # Context window
    print()
    print(b("  Context Window  ", nc) + c("dim", f"(last API call)", nc))
    pct = ctx["used_pct"]
    pct_str = f"{pct:.1f}%"
    print(f"  {ctx_bar(pct, 24)} {c('bold', pct_str, nc)} of {fmt_tokens(ctx['window_size'])}")
    print(f"  {fmt_tokens(ctx['last_total_input'])} / {fmt_tokens(ctx['window_size'])} tokens used")

    # Cost
    print()
    print(b("  Estimated Cost  ", nc) + c("dim", "(API pricing)", nc))
    cost = stats["cost_usd"]
    cost_color = "green" if cost < 1 else ("yellow" if cost < 5 else "red")
    print(f"  Session cost     {c(cost_color, f'${cost:.4f}', nc)}")
    if stats["cache_savings_usd"] > 0.0001:
        savings_str = f"${stats['cache_savings_usd']:.4f}"
        print(f"  Cache savings    {c('green', savings_str, nc)}")

    # Notes
    print()
    print(c("dim", f"  ⚠  {stats['pricing_note']}", nc))
    print(c("dim", "  ⚠  Input tokens from JSONL are streaming placeholders;", nc))
    print(c("dim", "     cache fields and output tokens are accurate.", nc))
    print(c("cyan", "━" * 58, nc))
    print()


def print_multi_report(sessions: list[dict], label: str, no_color: bool = False):
    nc = no_color
    if not sessions:
        print(f"No sessions found for: {label}")
        return

    total_input = sum(s["tokens"]["input"] for s in sessions)
    total_output = sum(s["tokens"]["output"] for s in sessions)
    total_cache_write = sum(s["tokens"]["cache_write"] for s in sessions)
    total_cache_read = sum(s["tokens"]["cache_read"] for s in sessions)
    total_cost = sum(s["cost_usd"] for s in sessions)
    total_savings = sum(s["cache_savings_usd"] for s in sessions)

    print()
    print(c("cyan", "━" * 68, nc))
    print(b(f"  cc-tokens  ·  {label}  ({len(sessions)} sessions)", nc))
    print(c("cyan", "━" * 68, nc))

    # Per-session table
    print()
    hdr = f"  {'Session':<10} {'Model':<20} {'Input':>8} {'Output':>8} {'Cache R':>8} {'Cost':>8}"
    print(b(hdr, nc))
    print(f"  {'─'*64}")
    for s in sessions:
        sid = (s.get("session_id") or "?")[:8]
        model_short = s["model_id"].replace("claude-", "").replace("-20250514", "")[:18]
        cost_color = "green" if s["cost_usd"] < 1 else "yellow"
        cost_str = f"${s['cost_usd']:.3f}"
        row = (
            f"  {sid:<10} "
            f"{c('magenta', model_short, nc):<20} "
            f"{fmt_tokens(s['tokens']['input']):>8} "
            f"{fmt_tokens(s['tokens']['output']):>8} "
            f"{fmt_tokens(s['tokens']['cache_read']):>8} "
            f"{c(cost_color, cost_str, nc):>8}"
        )
        print(row)

    print(f"  {'─'*64}")
    print(f"  {'TOTAL':<32} {fmt_tokens(total_input):>8} {fmt_tokens(total_output):>8} {fmt_tokens(total_cache_read):>8} {c('bold', f'${total_cost:.4f}', nc):>8}")
    if total_savings > 0.001:
        print(f"\n  {c('green', f'Cache saved you ~${total_savings:.4f} vs uncached', nc)}")

    print(c("cyan", "━" * 68, nc))
    print()


# ─── Entry point ─────────────────────────────────────────────────────────────

def main():
    args = sys.argv[1:]
    json_output = "--json" in args
    no_color = "--no-color" in args or json_output
    args = [a for a in args if a not in ("--json", "--no-color")]

    if "--all" in args or "--today" in args:
        sessions_paths = find_sessions_since(1)
        results = [r for r in (parse_session(p) for p in sessions_paths) if r]
        if json_output:
            print(json.dumps(results, indent=2, default=str))
        else:
            print_multi_report(results, "Today", no_color)
        return

    if "--week" in args:
        sessions_paths = find_sessions_since(7)
        results = [r for r in (parse_session(p) for p in sessions_paths) if r]
        if json_output:
            print(json.dumps(results, indent=2, default=str))
        else:
            print_multi_report(results, "Last 7 days", no_color)
        return

    # Single session
    if args and not args[0].startswith("--"):
        path = args[0]
    else:
        path = find_current_session()
        if not path:
            print("❌  No Claude Code sessions found in ~/.claude/projects/")
            print("   Make sure Claude Code has been used at least once.")
            sys.exit(1)

    stats = parse_session(path)
    if not stats:
        print(f"❌  Could not parse session: {path}")
        sys.exit(1)

    if json_output:
        print(json.dumps(stats, indent=2, default=str))
    else:
        print_session_report(stats, no_color)


if __name__ == "__main__":
    main()