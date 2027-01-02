# Shared by evaluate.sh and approve.sh. Source it; do not run it.
#
# The approval flag lives outside the project, so an agent whose writes are
# confined to the workspace cannot open its own approval window (#873).

# The project root, with symlinks resolved. Empty if it cannot be resolved.
review_project_dir() {
  (cd "${CLAUDE_PROJECT_DIR:-.}" 2>/dev/null && pwd -P)
}

# The directory that holds approval flags. The default name is distinctive so
# evaluate.sh can deny tool calls that mention it.
review_approval_dir() {
  printf '%s\n' "${REVIEW_APPROVAL_DIR:-${XDG_STATE_HOME:-${HOME:-}/.local/state}/review-agent-governance-approvals}"
}

# The flag path for the project in $1. REVIEW_APPROVAL_FLAG overrides it.
review_approval_flag() {
  if [ -n "${REVIEW_APPROVAL_FLAG:-}" ]; then
    printf '%s\n' "$REVIEW_APPROVAL_FLAG"
    return
  fi
  local key
  key=$(printf '%s' "$1" | node -e '
let s = "";
process.stdin.on("data", d => { s += d; }).on("end", () => {
  process.stdout.write(require("crypto").createHash("sha256").update(s).digest("hex").slice(0, 32));
});
') || return 1
  printf '%s/%s.approved\n' "$(review_approval_dir)" "$key"
}

# True when the directory holding path $1 resolves inside directory $2, or
# when either cannot be resolved (so an unknown location never counts as safe).
# A symlink at $1 also counts as inside: its target may be in the project,
# where the agent can create it.
review_path_inside_project() {
  local dir
  [ -L "$1" ] && return 0
  dir=$(cd "$(dirname "$1")" 2>/dev/null && pwd -P) || return 0
  [ -n "$2" ] || return 0
  case "$dir/" in
    "$2/"*) return 0 ;;
    *) return 1 ;;
  esac
}
