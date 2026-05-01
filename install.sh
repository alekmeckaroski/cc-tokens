#!/usr/bin/env bash
# install.sh — cc-tokens installer
# Usage: bash install.sh

set -e

SCRIPT_DIR="$HOME/.claude/scripts"
CMD_DIR="$HOME/.claude/commands"
REPO_RAW="https://raw.githubusercontent.com/YOUR_USERNAME/cc-tokens/main"

echo "📦  Installing cc-tokens..."

mkdir -p "$SCRIPT_DIR" "$CMD_DIR"

# Copy script
if [ -f "$(dirname "$0")/scripts/cc_tokens.py" ]; then
  # Local install (from cloned repo)
  cp "$(dirname "$0")/scripts/cc_tokens.py" "$SCRIPT_DIR/cc_tokens.py"
else
  # Remote install
  curl -fsSL "$REPO_RAW/scripts/cc_tokens.py" -o "$SCRIPT_DIR/cc_tokens.py"
fi

chmod +x "$SCRIPT_DIR/cc_tokens.py"

# Copy slash command
if [ -f "$(dirname "$0")/.claude/commands/tokens.md" ]; then
  cp "$(dirname "$0")/.claude/commands/tokens.md" "$CMD_DIR/tokens.md"
else
  curl -fsSL "$REPO_RAW/.claude/commands/tokens.md" -o "$CMD_DIR/tokens.md"
fi

echo ""
echo "✅  cc-tokens installed!"
echo ""
echo "   In Claude Code:     /tokens"
echo "   Today's sessions:   /tokens --all"
echo "   Last 7 days:        /tokens --week"
echo "   From terminal:      python3 ~/.claude/scripts/cc_tokens.py"
echo ""
echo "   Requires Python 3.8+ (stdlib only, no pip install needed)"
echo ""