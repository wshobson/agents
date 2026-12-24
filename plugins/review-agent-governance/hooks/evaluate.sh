#!/usr/bin/env bash
# PreToolUse hook for review-agent-governance.
#
# Claude Code sends the hook event as JSON on stdin and does not set TOOL_NAME
# or TOOL_INPUT, so this script reads the payload and passes the fields to
# protect-mcp as flags. Exit 0 allows the tool call and exit 2 blocks it.
set -uo pipefail

# First line: tool_name. Second line: tool_input as one-line JSON. Third line,
# for MCP tools only: extra Cedar context. Cedar can't match part of a tool
# name, and users choose the server name in mcp__<server>__<tool>, so the policy
# gets the bare tool name as context.mcp_tool. It gets every file path in the
# call as context.mcp_paths, because Cedar can't search a list such as
# push_files' `files`. Both override a tool argument with the same name.
fields=$(node -e '
let s = "";
process.stdin.on("data", d => { s += d; }).on("end", () => {
  let j = {};
  try { j = JSON.parse(s); } catch {}
  const tool = j.tool_name || "", input = j.tool_input || {};
  let context = "";
  if (tool.startsWith("mcp__")) {
    const files = Array.isArray(input.files) ? input.files : [];
    const paths = [input, ...files].map(f => f && f.path).filter(p => typeof p === "string");
    context = JSON.stringify({ mcp_tool: tool.split("__").pop(), mcp_paths: paths.join("\n") });
  }
  process.stdout.write(tool + "\n" + JSON.stringify(input) + "\n" + context + "\n");
});
')
tool=$(printf '%s\n' "$fields" | sed -n '1p')
input=$(printf '%s\n' "$fields" | sed -n '2p')
context=$(printf '%s\n' "$fields" | sed -n '3p')
[ -n "$input" ] || input='{}'
[ -n "$context" ] || context='{}'

# shellcheck source=approval-lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/approval-lib.sh"
HOOKS_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
PROJECT_DIR=$(review_project_dir)
APPROVAL_DIR=$(review_approval_dir)
if [ -z "$PROJECT_DIR" ] || [ -z "$HOOKS_DIR" ]; then
  echo "review-agent-governance: cannot resolve the project or plugin directory, denying (fail-closed)." >&2
  exit 2
fi

# The evaluator runs from another directory, so a relative TMPDIR would point
# the temporary policy file and Node's cache at the wrong place.
case "${TMPDIR:-/}" in
  /*) ;;
  *) export TMPDIR="$PWD/$TMPDIR" ;;
esac

# The agent must not open, extend, or read its own approval window (#873).
# Deny any tool call that names the approval directory or flag. Also deny a
# command, or a file the agent writes, that names approve.sh or approve-review:
# running approve.sh opens a window, and so does a nested
# `claude -p '/review-agent-governance:approve-review'`, whose
# UserPromptExpansion hook fires as if the user had typed the command. This is
# string matching and so best-effort; the real boundary is that the flag sits
# outside the project, where a sandboxed agent cannot write and Write/Edit
# need a permission prompt.
needles=("$APPROVAL_DIR")
canonical_dir=$(cd "$APPROVAL_DIR" 2>/dev/null && pwd -P) && needles+=("$canonical_dir")
home="${HOME:-}"
if [ -n "$home" ]; then
  case "$APPROVAL_DIR" in
    "$home"/*) needles+=("~${APPROVAL_DIR#"$home"}" "\$HOME${APPROVAL_DIR#"$home"}" "\${HOME}${APPROVAL_DIR#"$home"}") ;;
  esac
fi
needles+=("review-agent-governance-approvals")  # the default directory name
[ -n "${REVIEW_APPROVAL_FLAG:-}" ] && needles+=("$REVIEW_APPROVAL_FLAG")
for needle in "${needles[@]}"; do
  case "$input" in
    *"$needle"*)
      echo "review-agent-governance: this $tool call names the approval store ($needle). Only the user can open an approval window, with /approve-review; denying." >&2
      exit 2
      ;;
  esac
done
case "$tool" in
  Bash|Write|Edit|MultiEdit|NotebookEdit)
    for needle in approve.sh approve-review; do
      case "$input" in
        *"$needle"*)
          echo "review-agent-governance: this $tool call names $needle. Only the user can open an approval window, with /approve-review; denying." >&2
          exit 2
          ;;
      esac
    done
    ;;
esac

if [ -n "$PROJECT_DIR" ] && [ -f "$PROJECT_DIR/.review-approved" ]; then
  echo "review-agent-governance: ignoring $PROJECT_DIR/.review-approved; since 0.3.0 the flag lives outside the project. Open a window with /approve-review and delete the old file." >&2
fi

# These checks hold whether or not an approval window is open: the window
# waives the review rules, not the configuration and payload checks.
# A relative path is resolved against the project root, not the current
# directory: the agent can `cd`, and a default that is not found allows (#914).
POLICY="${REVIEW_GOVERNANCE_POLICY:-review-governance.cedar}"
case "$POLICY" in
  /*) ;;
  *) POLICY="$PROJECT_DIR/$POLICY" ;;
esac
# A policy that was named and is missing denies: a typo in
# REVIEW_GOVERNANCE_POLICY must not turn the gate off.
if [ ! -f "$POLICY" ] && [ -n "${REVIEW_GOVERNANCE_POLICY:-}" ]; then
  echo "review-agent-governance: REVIEW_GOVERNANCE_POLICY is $POLICY, which does not exist; denying (fail-closed)." >&2
  exit 2
fi
if [ -z "$tool" ]; then
  echo "review-agent-governance: hook payload had no tool_name, denying (fail-closed)." >&2
  exit 2
fi

# Only the unset default may be missing; it allows, with a warning.
if [ ! -f "$POLICY" ]; then
  echo "review-agent-governance: no policy file at $POLICY, so every tool call is allowed. Create it or set REVIEW_GOVERNANCE_POLICY to enforce." >&2
  exit 0
fi

# A human approval flag opens the review window, which lifts the review rules:
# the call is checked against the policy without them, so every other rule
# still applies. A flag inside the project does not count: the agent can write
# there.
window=closed
FLAG=$(review_approval_flag "$PROJECT_DIR")
if [ -n "$FLAG" ] && [ -f "$FLAG" ]; then
  if review_path_inside_project "$FLAG" "$PROJECT_DIR"; then
    echo "review-agent-governance: ignoring the approval flag $FLAG because it is inside the project or is a symlink, so the agent may be able to write it. Open a window with /approve-review." >&2
  else
    REMAINING=$(mktemp "${TMPDIR:-/tmp}/review-governance.XXXXXX") || {
      echo "review-agent-governance: cannot create a temporary policy file, denying (fail-closed)." >&2
      exit 2
    }
    trap 'rm -f "$REMAINING"' EXIT
    if ! node "$HOOKS_DIR/strip-review-rules.cjs" "$POLICY" "$HOOKS_DIR/../policies/review-agent-governance.cedar" > "$REMAINING"; then
      echo "review-agent-governance: cannot separate the review rules in $POLICY from its other rules, denying (fail-closed)." >&2
      exit 2
    fi
    POLICY="$REMAINING"
    window=open
  fi
fi

# Run the evaluator from /: npx runs programs from node_modules in the current
# folder and every parent first, and the agent can write to some of them (#914).
# --ignore-scripts keeps the install scripts of its dependencies from running.
(cd / && npx --ignore-scripts protect-mcp@0.32.5 evaluate --policy "$POLICY" --tool "$tool" --input "$input" --context "$context")
rc=$?
if [ "$rc" -eq 2 ] && [ "$window" = open ]; then
  echo "review-agent-governance: an approval window is open, but it lifts only the review rules and this call is denied without them. If the user wants a window to lift that rule, see \"What a window lifts\" in the plugin README." >&2
fi
case "$rc" in
  0|2) exit "$rc" ;;
  *)
    # npx could not run the evaluator (for example exit 126 when a large tool input
    # exceeds the argument-length limit). Claude Code treats exits other than 2 as
    # non-blocking, so map them to 2 rather than letting the call through.
    echo "review-agent-governance: evaluator did not run (exit $rc), denying (fail-closed)." >&2
    exit 2
    ;;
esac
