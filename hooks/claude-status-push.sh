#!/bin/sh
# Forward a Claude Code hook payload (stdin JSON) to claude-status.
# Must stay silent and always exit 0: UserPromptSubmit/SessionStart stdout is
# injected into model context, and a failing hook must never break a turn.
{
  payload=$(cat)
  cfg=${CLAUDE_CONFIG_DIR:-$HOME/.claude}
  # JSON-escape, then escape again for the sed replacement (\, | delimiter, & match).
  cfg_json=$(printf '%s' "$cfg" | sed 's/\\/\\\\/g; s/"/\\"/g' | sed 's/\\/\\\\/g; s/[|&]/\\&/g')
  printf '%s' "$payload" \
    | sed "1s|^[[:space:]]*{|{\"config_dir\":\"$cfg_json\",|" \
    | curl -sS --max-time 1 -H 'Content-Type: application/json' --data-binary @- \
        "http://127.0.0.1:${CLAUDE_STATUS_PORT:-38787}/event"
} >/dev/null 2>&1
exit 0
