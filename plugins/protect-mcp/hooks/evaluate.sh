#!/usr/bin/env bash
# PreToolUse hook for protect-mcp.
#
# Claude Code sends the hook event as JSON on stdin and does not set TOOL_NAME
# or TOOL_INPUT, so this script reads the payload and passes the fields to
# protect-mcp as flags. Exit 0 allows the tool call and exit 2 blocks it.
set -uo pipefail

HOOKS_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
PROJECT_DIR=$(cd "${CLAUDE_PROJECT_DIR:-.}" 2>/dev/null && pwd -P)
if [ -z "$PROJECT_DIR" ] || [ -z "$HOOKS_DIR" ]; then
  echo "protect-mcp: cannot resolve the project or plugin directory, denying (fail-closed)." >&2
  exit 2
fi

# The evaluator runs from another directory, so a relative TMPDIR would put
# Node's cache in the plugin.
case "${TMPDIR:-/}" in
  /*) ;;
  *) export TMPDIR="$PWD/$TMPDIR" ;;
esac

# A relative path is resolved against the project root, not the current
# directory: the agent can `cd`, and a default that is not found allows (#914).
POLICY="${PROTECT_MCP_POLICY:-protect.cedar}"
case "$POLICY" in
  /*) ;;
  *) POLICY="$PROJECT_DIR/$POLICY" ;;
esac
if [ ! -f "$POLICY" ]; then
  # A policy that was named and is missing denies: a typo in PROTECT_MCP_POLICY
  # must not turn the gate off. Only the unset default allows, with a warning.
  if [ -n "${PROTECT_MCP_POLICY:-}" ]; then
    echo "protect-mcp: PROTECT_MCP_POLICY is $POLICY, which does not exist; denying (fail-closed)." >&2
    exit 2
  fi
  echo "protect-mcp: no policy file at $POLICY, so every tool call is allowed. Create it or set PROTECT_MCP_POLICY to enforce." >&2
  exit 0
fi

# First line: tool_name. Second line: tool_input as one-line JSON.
fields=$(node -e '
let s = "";
process.stdin.on("data", d => { s += d; }).on("end", () => {
  let j = {};
  try { j = JSON.parse(s); } catch {}
  process.stdout.write((j.tool_name || "") + "\n" + JSON.stringify(j.tool_input || {}) + "\n");
});
')
tool=$(printf '%s\n' "$fields" | sed -n '1p')
input=$(printf '%s\n' "$fields" | sed -n '2p')
[ -n "$input" ] || input='{}'

if [ -z "$tool" ]; then
  echo "protect-mcp: hook payload had no tool_name, denying (fail-closed)." >&2
  exit 2
fi

# Run the evaluator from the plugin directory: npx looks in the current
# project's node_modules and .npmrc first, and the agent can write both (#914).
(cd "$HOOKS_DIR" && npx protect-mcp@0.32.5 evaluate --policy "$POLICY" --tool "$tool" --input "$input")
rc=$?
case "$rc" in
  0|2) exit "$rc" ;;
  *)
    # npx could not run the evaluator (for example exit 126 when a large tool input
    # exceeds the argument-length limit). Claude Code treats exits other than 2 as
    # non-blocking, so map them to 2 rather than letting the call through.
    echo "protect-mcp: evaluator did not run (exit $rc), denying (fail-closed)." >&2
    exit 2
    ;;
esac
