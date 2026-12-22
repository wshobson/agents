#!/usr/bin/env bash
# Opens or closes the review approval window. Both entry points are human:
#
#   - UserPromptExpansion hook: Claude Code runs this, with the event JSON on
#     stdin, when the user types /approve-review. The event does not fire for
#     the model's tool calls. It does fire in a nested `claude -p` session
#     that the agent starts from Bash, so evaluate.sh denies commands and
#     written files that name approve-review; that check is best-effort.
#   - Terminal: the user runs `approve.sh open [reason]` or `approve.sh close`
#     from the project root, outside Claude Code.
#
# The flag is written outside the project (see approval-lib.sh), and
# evaluate.sh denies tool calls that name this script or the flag directory.
set -uo pipefail
# shellcheck source=approval-lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/approval-lib.sh"

if [ $# -gt 0 ]; then
  action="$1"; shift
  reason="$*"
else
  # First line: "ok" when the event is this plugin's own /approve-review
  # command. Second line: command_args on one line.
  fields=$(node -e '
let s = "";
process.stdin.on("data", d => { s += d; }).on("end", () => {
  let j = {};
  try { j = JSON.parse(s); } catch {}
  // Another plugin, a project or user command, or an MCP prompt can also be
  // named approve-review, so require the source and the full plugin name.
  const ours = j.expansion_type === "slash_command" &&
    j.command_source === "plugin" &&
    j.command_name === "review-agent-governance:approve-review";
  const args = typeof j.command_args === "string" ? j.command_args : "";
  process.stdout.write((ours ? "ok" : "") + "\n" + args.replace(/[\r\n]+/g, " ").trim() + "\n");
});
')
  ours=$(printf '%s\n' "$fields" | sed -n '1p')
  args=$(printf '%s\n' "$fields" | sed -n '2p')
  # Some other command expanded; nothing to do.
  [ "$ours" = "ok" ] || exit 0
  case "$args" in
    close|--close) action=close; reason="" ;;
    *) action=open; reason="$args" ;;
  esac
fi

PROJECT_DIR=$(review_project_dir)
if [ -z "$PROJECT_DIR" ]; then
  echo "review-agent-governance: cannot resolve the project directory; no approval window opened." >&2
  exit 2
fi
FLAG=$(review_approval_flag "$PROJECT_DIR") || {
  echo "review-agent-governance: cannot compute the approval flag path; no approval window opened." >&2
  exit 2
}

case "$action" in
  open)
    mkdir -p -m 700 "$(dirname "$FLAG")" || exit 2
    if review_path_inside_project "$FLAG" "$PROJECT_DIR"; then
      echo "review-agent-governance: the approval flag $FLAG is inside the project or is a symlink, so the agent may be able to write it. Set REVIEW_APPROVAL_DIR or REVIEW_APPROVAL_FLAG to a path outside $PROJECT_DIR." >&2
      exit 2
    fi
    TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    {
      echo "approved_at=$TS"
      echo "project=$PROJECT_DIR"
      if [ -n "$reason" ]; then echo "reason=$reason"; fi
    } > "$FLAG" || exit 2
    # Unsigned log in the project, for the operator. evaluate.sh never reads it.
    mkdir -p "$PROJECT_DIR/review-receipts/approvals" &&
      TS="$TS" REASON="$reason" node -e '
process.stdout.write(JSON.stringify({ approved_at: process.env.TS, reason: process.env.REASON }, null, 2) + "\n");
' > "$PROJECT_DIR/review-receipts/approvals/$TS.json"
    echo "Review approval window opened at $TS for $PROJECT_DIR."
    if [ -n "$reason" ]; then echo "Reason: $reason"; fi
    echo "The review rules are lifted until the user types /approve-review close. Every other policy rule still applies."
    ;;
  close)
    # Report closure only once the flag is gone; a flag that is already
    # absent counts as closed.
    if ! rm -f "$FLAG" || [ -e "$FLAG" ] || [ -L "$FLAG" ]; then
      echo "review-agent-governance: could not remove the approval flag $FLAG; the window is still open. Remove it by hand." >&2
      exit 2
    fi
    echo "Review approval window closed for $PROJECT_DIR."
    ;;
  *)
    echo "usage: approve.sh open [reason] | approve.sh close" >&2
    exit 1
    ;;
esac
