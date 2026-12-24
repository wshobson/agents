#!/usr/bin/env bash
# run-tests.sh — guard review-agent-governance.cedar against the in-on-String
# forbid bug (#598) and the protect-mcp 0.7 entity-shape regression (#705).
# Part A (grep) always runs; Part B (cedar validate) runs only if the `cedar`
# CLI is installed, else SKIPs without failing. Part C exercises hooks.json
# via stdin when node, npx, and python3 are present.
# Exit codes: 0 pass, 1 fail.
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR" || { echo "FAIL: cannot cd to script dir: $SCRIPT_DIR"; exit 1; }
unset CLAUDE_PROJECT_DIR  # relative policy paths resolve against it
POLICY="../policies/review-agent-governance.cedar"
SCHEMA="../policies/review-agent-governance.cedarschema"

[ -f "$POLICY" ] || { echo "FAIL: policy file not found: $POLICY"; exit 1; }

PASS=0; FAIL=0
pass() { echo "PASS: ${1:-?}"; PASS=$((PASS+1)); }
fail() { echo "FAIL: ${1:-?}"; FAIL=$((FAIL+1)); }

echo "=== Part A: no in-on-String forbid pattern (always runs) ==="
# Check policy code only: strip `//` comment lines first, so a string that
# appears only in a comment cannot satisfy (or trip) a guard.
CODE=$(grep -vE '^[[:space:]]*//' "$POLICY")
# The bug pattern is `context.<attr> in [` inside a forbid rule. The fixed form
# is `[ ... ].contains(context.<attr>)`. Flatten whitespace first so a reformat
# that splits the expression across lines can't slip past the guard.
attr_re='context\.[a-zA-Z_][a-zA-Z0-9_]*[[:space:]]+in[[:space:]]*\['
flat=$(printf '%s\n' "$CODE" | tr '\n' ' ' | tr -s '[:space:]' ' ')
if printf '%s' "$flat" | grep -qE "$attr_re"; then
  fail "policy still uses 'context.<attr> in [ ... ]' (the discarded-forbid bug)"
  grep -nE "$attr_re" "$POLICY" 2>/dev/null || echo "  (match spans multiple lines)"
else
  pass "no in-on-String forbid pattern present"
fi
# And assert a fixed idiom is actually used: either the #598
# `[ ... ].contains(context.<attr>)` form or the protect-mcp 0.7
# `context.input.<field> like "..."` form (see #705).
if printf '%s\n' "$CODE" | grep -qE '\]\.contains\(context\.'; then
  pass "policy uses [ ... ].contains(context.<attr>)"
elif printf '%s\n' "$CODE" | grep -qE 'context\.input\.[a-z_]+ like '; then
  pass "policy uses context.input.<field> like (0.7 shape)"
else
  fail "policy uses neither the .contains() nor the 0.7 like idiom"
fi
# The shipped policy must target the entity shape protect-mcp >= 0.7
# evaluates; the pre-0.7 per-tool actions never match and silently permit.
if printf '%s\n' "$CODE" | grep -q 'Action::"MCP::Tool::call"'; then
  pass "policy targets Action::\"MCP::Tool::call\" (0.7 shape)"
else
  fail "policy does not target Action::\"MCP::Tool::call\" (see #705)"
fi

echo "=== Part B: cedar validate against schema (if cedar CLI present) ==="
if command -v cedar >/dev/null 2>&1; then
  if cedar validate --policies "$POLICY" --schema "$SCHEMA"; then
    pass "cedar validate succeeds (policy is well-typed)"
  else
    fail "cedar validate failed"
  fi
else
  echo "SKIP: 'cedar' CLI not found — Part B skipped (Part A still gates)."
fi

echo "=== Part C: hooks.json commands with the payload on stdin (if node present) ==="
# Claude Code runs the command from hooks.json with the event JSON on stdin and
# sets no TOOL_NAME variable. Run the exact command string the same way.
if command -v node >/dev/null 2>&1 && command -v npx >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
  PLUGIN_ROOT="$(cd .. && pwd)"
  PRE_CMD="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["hooks"]["PreToolUse"][0]["hooks"][0]["command"])' "$PLUGIN_ROOT/hooks/hooks.json")"
  WORKDIR="$(mktemp -d)"; trap 'rm -rf "$WORKDIR"' EXIT

  CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_GOVERNANCE_POLICY="$POLICY" REVIEW_APPROVAL_FLAG="$WORKDIR/absent" \
    bash -c "$PRE_CMD" < fixtures/pretool-allow-read.json >/dev/null 2>&1
  [ $? -eq 0 ] && pass "hooks.json PreToolUse allows Read (stdin payload)" || fail "hooks.json PreToolUse blocked Read"

  hook() {
    CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_GOVERNANCE_POLICY="$POLICY" REVIEW_APPROVAL_FLAG="$WORKDIR/absent" \
      bash -c "$PRE_CMD" 2>&1
  }
  # payload <tool> <input field> <value>: one PreToolUse event as JSON.
  payload() {
    python3 -c 'import json,sys; print(json.dumps({"tool_name": sys.argv[1], "tool_input": {sys.argv[2]: sys.argv[3]}, "session_id": "test"}))' "$@"
  }
  # A deny must come from the policy. evaluate.sh also exits 2 when the
  # evaluator cannot run, and protect-mcp exits 2 when a policy errors, so
  # require protect-mcp's cedar_deny reason and reject the fail-closed paths.
  check_deny() {
    local out rc
    out=$(hook); rc=$?
    if [ "$rc" -eq 2 ] && ! printf '%s' "$out" | grep -q 'evaluator did not run' \
      && printf '%s' "$out" | grep -q 'cedar_deny'; then
      pass "hooks.json PreToolUse denies $1"
    else
      fail "hooks.json PreToolUse did not deny $1 by policy (exit $rc): $(printf '%s' "$out" | tail -n 1)"
    fi
  }
  # An allow must come from the policy too: evaluate.sh also exits 0, with a
  # "no policy file at" warning, when the policy path is wrong.
  check_allow() {
    local out rc
    out=$(hook); rc=$?
    if [ "$rc" -eq 0 ] && ! printf '%s' "$out" | grep -q 'no policy file at'; then
      pass "hooks.json PreToolUse allows $1"
    else
      fail "hooks.json PreToolUse blocked $1 or skipped the policy (exit $rc)"
    fi
  }

  # Regression test for #705: the shipped policy previously used an entity
  # shape protect-mcp 0.7 does not evaluate, so every call was permitted.
  check_deny "'gh pr merge 42' without approval (#705)" < fixtures/pretool-deny-bash-merge.json
  # Rewordings that a prefix-only match misses.
  check_deny "a compound command" <<<"$(payload Bash command 'cd repo && gh pr merge 42')"
  check_deny "env, a variable, and an absolute gh path" <<<"$(payload Bash command 'GH_TOKEN=x env /usr/local/bin/gh pr review 42 --approve')"
  check_deny "a --repo flag before the subcommand" <<<"$(payload Bash command 'gh --repo o/r pr merge 42')"
  check_deny "a gh api write" <<<"$(payload Bash command 'gh api -X PUT repos/o/r/pulls/42/merge')"
  check_deny "a gh api graphql call" <<<"$(payload Bash command 'gh api graphql -f query=mutation{mergePullRequest}')"
  check_deny "a gh api attached field flag" <<<"$(payload Bash command 'gh api repos/o/r/issues/1/comments -fbody=x')"
  check_deny "a gh api GET flag followed by POST" <<<"$(payload Bash command 'gh api repos/o/r/issues/1/comments -X GET -X POST -f body=x')"
  check_deny "git -C pushing to main" <<<"$(payload Bash command 'git -C . push origin main')"
  check_deny "a -P global option before a force push" <<<"$(payload Bash command 'git -P push --force origin feature')"
  check_deny "two spaces between git and a force push" <<<"$(payload Bash command 'git  push --force origin feature')"
  check_deny "a tab after a global option before a force push" <<<"$(payload Bash command "$(printf 'git -P\tpush --force origin feature')")"
  check_deny "a push to main followed by ; true" <<<"$(payload Bash command 'git push origin main; true')"
  check_deny "a push to main followed by && true" <<<"$(payload Bash command 'git push origin main && true')"
  check_deny "a push to a quoted \"main\"" <<<"$(payload Bash command 'git push origin "main"')"
  check_deny "a force push to any branch" <<<"$(payload Bash command 'git push --force-with-lease origin feature')"
  check_deny "a mirror push" <<<"$(payload Bash command 'git push --mirror origin')"
  check_deny "a +refspec force push" <<<"$(payload Bash command 'git push origin +feature')"
  check_deny "a :branch remote delete" <<<"$(payload Bash command 'git push origin :feature')"
  check_deny "a --delete remote delete" <<<"$(payload Bash command 'git push origin --delete feature')"
  check_deny "a --prune push" <<<"$(payload Bash command 'git push --prune origin')"
  check_deny "a --all push" <<<"$(payload Bash command 'git push --all origin')"
  check_deny "a bundled -uf force push" <<<"$(payload Bash command 'git push -uf origin feature')"
  check_deny "a bundled -df delete" <<<"$(payload Bash command 'git push -df origin feature')"
  check_deny "a bundled -fd force delete" <<<"$(payload Bash command 'git push -fd origin feature')"
  check_deny "a workflow write through ./" <<<"$(payload Write file_path '/repo/.github/./workflows/ci.yml')"
  # False-positive guards: branch names that contain a protected name, a
  # read that mentions comments, and a plain gh api read.
  check_allow "'git push origin maintenance'" <<<"$(payload Bash command 'git push origin maintenance')"
  check_allow "'git push origin feature:feature'" <<<"$(payload Bash command 'git push origin feature:feature')"
  # Other git commands that mention push or main are not pushes.
  check_allow "a commit message that mentions push" <<<"$(payload Bash command 'git commit -m "Add push notification handler"')"
  check_allow "'git stash push -m \"wip\"'" <<<"$(payload Bash command 'git stash push -m "wip"')"
  check_allow "a commit message that mentions main" <<<"$(payload Bash command 'git commit -m "fix main"')"
  check_allow "'gh pr view 42 --comments'" <<<"$(payload Bash command 'gh pr view 42 --comments')"
  check_allow "'gh api repos/o/r/pulls/42'" <<<"$(payload Bash command 'gh api repos/o/r/pulls/42')"

  # The same actions through an MCP server. Users choose the server name.
  # mcp <tool> <input JSON>: one PreToolUse event as JSON.
  mcp() {
    python3 -c 'import json,sys; print(json.dumps({"tool_name": sys.argv[1], "tool_input": json.loads(sys.argv[2]), "session_id": "test"}))' "$@"
  }
  check_deny "an MCP merge" <<<"$(mcp mcp__github__merge_pull_request '{"pullNumber": 42}')"
  check_deny "an MCP merge from a plugin's server" <<<"$(mcp mcp__plugin_github_github__merge_pull_request '{"pullNumber": 42}')"
  check_deny "an MCP merge from a server with any name" <<<"$(mcp mcp__work__merge_pull_request '{"pullNumber": 42}')"
  check_deny "an MCP merge with no arguments" <<<"$(mcp mcp__github__merge_pull_request '{}')"
  check_deny "an MCP merge whose arguments claim another tool" <<<"$(mcp mcp__github__merge_pull_request '{"mcp_tool": "get_me", "mcp_paths": ""}')"
  check_deny "an MCP commit to main with an argument named input" <<<"$(mcp mcp__github__create_or_update_file '{"branch": "main", "path": "a.txt", "input": {"branch": "feature"}}')"
  check_deny "an MCP issue update with an argument named input" <<<"$(mcp mcp__github__issue_write '{"method": "update", "input": {"method": "create"}}')"
  check_deny "an MCP review" <<<"$(mcp mcp__github__pull_request_review_write '{"method": "create", "event": "APPROVE"}')"
  check_deny "an MCP comment" <<<"$(mcp mcp__github__add_issue_comment '{"issue_number": 1, "body": "x"}')"
  check_deny "an MCP issue update" <<<"$(mcp mcp__github__issue_write '{"method": "update", "issue_number": 1, "state": "closed"}')"
  check_deny "an MCP dismissal of a security alert" <<<"$(mcp mcp__github__update_dependabot_alert '{"alertNumber": 1, "state": "dismissed"}')"
  check_deny "an MCP commit to main" <<<"$(mcp mcp__github__create_or_update_file '{"branch": "main", "path": "a.txt", "content": "x"}')"
  check_deny "an MCP file delete on refs/heads/main" <<<"$(mcp mcp__github__delete_file '{"branch": "refs/heads/main", "path": "a.txt"}')"
  check_deny "an MCP commit of a workflow to a feature branch" <<<"$(mcp mcp__github__create_or_update_file '{"branch": "feature", "path": ".github/workflows/ci.yml", "content": "x"}')"
  check_deny "an MCP push with a workflow among its files" <<<"$(mcp mcp__github__push_files '{"branch": "feature", "files": [{"path": "a.txt", "content": "x"}, {"path": ".github/workflows/ci.yml", "content": "x"}]}')"
  check_allow "an MCP push to a feature branch" <<<"$(mcp mcp__github__push_files '{"branch": "feature", "files": [{"path": "a.txt", "content": "see .github/workflows/ci.yml"}]}')"
  check_allow "an MCP read of reviews" <<<"$(mcp mcp__github__get_pull_request_reviews '{"pullNumber": 42}')"
  check_allow "an MCP read of a pull request" <<<"$(mcp mcp__github__pull_request_read '{"method": "get", "pullNumber": 42}')"
  check_allow "opening a pull request through MCP" <<<"$(mcp mcp__github__create_pull_request '{"head": "feature", "base": "main", "title": "x"}')"
  check_allow "opening an issue through MCP" <<<"$(mcp mcp__github__issue_write '{"method": "create", "title": "x"}')"
  check_allow "an unrelated MCP tool" <<<"$(mcp mcp__docs__search '{"query": "merge_pull_request"}')"

  # A named policy that is missing denies. Only the unset default allows (#870).
  out=$(CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_GOVERNANCE_POLICY="$WORKDIR/no-such-policy.cedar" REVIEW_APPROVAL_FLAG="$WORKDIR/absent" \
    bash -c "$PRE_CMD" < fixtures/pretool-deny-bash-merge.json 2>&1); rc=$?
  if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q "does not exist"; then
    pass "a missing REVIEW_GOVERNANCE_POLICY file denies (exit 2)"
  else
    fail "a missing REVIEW_GOVERNANCE_POLICY file did not deny (exit $rc)"
  fi
  (cd "$WORKDIR" && env -u REVIEW_GOVERNANCE_POLICY CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_APPROVAL_FLAG="$WORKDIR/absent" \
    bash -c "$PRE_CMD" < "$OLDPWD/fixtures/pretool-allow-read.json" >/dev/null 2>"$WORKDIR/default.stderr"); rc=$?
  [ "$rc" -eq 0 ] && pass "the unset default with no policy file allows" || fail "the unset default did not allow (exit $rc)"
  if grep -q "every tool call is allowed" "$WORKDIR/default.stderr"; then pass "the unset default warns on stderr"; else fail "the unset default did not warn"; fi

  # An open window lifts the review rules only. A named policy that is
  # missing is a configuration error and still denies, as does a payload with
  # no tool name.
  touch "$WORKDIR/approved"
  out=$(CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_GOVERNANCE_POLICY="$WORKDIR/missing.cedar" REVIEW_APPROVAL_FLAG="$WORKDIR/approved" \
    bash -c "$PRE_CMD" < fixtures/pretool-allow-read.json 2>&1); rc=$?
  if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q "does not exist"; then
    pass "an open window does not let a missing REVIEW_GOVERNANCE_POLICY pass"
  else
    fail "an open window let a missing REVIEW_GOVERNANCE_POLICY pass (exit $rc)"
  fi
  out=$(CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_GOVERNANCE_POLICY="$POLICY" REVIEW_APPROVAL_FLAG="$WORKDIR/approved" \
    bash -c "$PRE_CMD" <<<'{"session_id": "test"}' 2>&1); rc=$?
  if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q "no tool_name"; then
    pass "an open window does not let a payload with no tool_name pass"
  else
    fail "an open window let a payload with no tool_name pass (exit $rc)"
  fi
  CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_GOVERNANCE_POLICY="$POLICY" REVIEW_APPROVAL_FLAG="$WORKDIR/approved" \
    bash -c "$PRE_CMD" < fixtures/pretool-deny-bash-merge.json >/dev/null 2>&1
  [ $? -eq 0 ] && pass "an open window lifts the review rules" || fail "an open window did not lift the review rules"

  # An open window lifts the review rules only: any other rule still applies.
  # windowed <label> <allow|deny> <policy file> <payload>
  windowed() {
    local out rc
    out=$(CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_GOVERNANCE_POLICY="$3" REVIEW_APPROVAL_FLAG="$WORKDIR/approved" \
      bash -c "$PRE_CMD" <<<"$4" 2>&1); rc=$?
    if [ "$2" = allow ] && [ "$rc" -eq 0 ]; then pass "in an open window, $1"
    elif [ "$2" = deny ] && [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q 'cedar_deny'; then pass "in an open window, $1"
    else fail "in an open window, not true: $1 (exit $rc): $(printf '%s' "$out" | tail -n 1)"
    fi
  }
  read_json="$(cat fixtures/pretool-allow-read.json)"
  window_merge_json="$(cat fixtures/pretool-deny-bash-merge.json)"
  echo 'forbid (principal, action, resource);' > "$WORKDIR/deny-all.cedar"
  windowed "a custom policy that denies every call still denies Read" deny "$WORKDIR/deny-all.cedar" "$read_json"
  windowed "a custom policy that denies every call still denies a merge" deny "$WORKDIR/deny-all.cedar" "$window_merge_json"
  { cat "$POLICY"; echo 'forbid (principal, action, resource == Tool::"Read");'; } > "$WORKDIR/no-read.cedar"
  windowed "a rule added to the shipped policy still denies" deny "$WORKDIR/no-read.cedar" "$read_json"
  windowed "the shipped rules next to an added rule are lifted" allow "$WORKDIR/no-read.cedar" "$window_merge_json"
  # With the review rules lifted, a call still needs a permit.
  sed 's/^permit (.*/permit (principal, action, resource == Tool::"Read");/' "$POLICY" > "$WORKDIR/read-only.cedar"
  windowed "the shipped MCP rules are lifted" allow "$POLICY" "$(mcp mcp__github__merge_pull_request '{"pullNumber": 42}')"
  windowed "a call that no permit matches is still denied" deny "$WORKDIR/read-only.cedar" "$window_merge_json"
  linear_json="$(payload Bash command 'linear issue close 7')"
  # The comment and the string both hold a ";", which ends neither.
  linear_rule='forbid (principal, action, resource == Tool::"Bash") // Linear; ours
    when { context.input.command like "*linear *" && context.input.command != ";" };'
  { cat "$POLICY"; printf '%s\n' "$linear_rule"; } > "$WORKDIR/custom.cedar"
  windowed "a custom rule without the annotation still denies" deny "$WORKDIR/custom.cedar" "$linear_json"
  { cat "$POLICY"; printf '@approval("review")\n%s\n' "$linear_rule"; } > "$WORKDIR/annotated.cedar"
  windowed 'a custom rule annotated @approval("review") is lifted' allow "$WORKDIR/annotated.cedar" "$linear_json"
  out=$(CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_GOVERNANCE_POLICY="$WORKDIR/annotated.cedar" REVIEW_APPROVAL_FLAG="$WORKDIR/absent" \
    bash -c "$PRE_CMD" <<<"$linear_json" 2>&1); rc=$?
  if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q 'cedar_deny'; then
    pass "without a window, an annotated rule denies"
  else
    fail "without a window, an annotated rule did not deny (exit $rc)"
  fi
  echo 'forbid (principal, action, resource == Tool::"Read' > "$WORKDIR/broken.cedar"
  out=$(CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" REVIEW_GOVERNANCE_POLICY="$WORKDIR/broken.cedar" REVIEW_APPROVAL_FLAG="$WORKDIR/approved" \
    bash -c "$PRE_CMD" < fixtures/pretool-deny-bash-merge.json 2>&1); rc=$?
  [ "$rc" -eq 2 ] && pass "an open window does not let a broken policy pass" || fail "an open window let a broken policy pass (exit $rc)"

  # #873: the agent must not be able to open its own approval window. Run from
  # a project directory with the approval store outside it, as Claude Code does.
  PROJ="$WORKDIR/project"; STORE="$WORKDIR/state/review-agent-governance-approvals"
  mkdir -p "$PROJ"
  POLICY_ABS="$(cd "$(dirname "$POLICY")" && pwd -P)/$(basename "$POLICY")"
  APPROVE_CMD="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["hooks"]["UserPromptExpansion"][0]["hooks"][0]["command"])' "$PLUGIN_ROOT/hooks/hooks.json" 2>/dev/null)"
  in_project() {
    (cd "$PROJ" && env -u REVIEW_APPROVAL_FLAG CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" CLAUDE_PROJECT_DIR="$PROJ" \
      REVIEW_APPROVAL_DIR="$STORE" REVIEW_GOVERNANCE_POLICY="$POLICY_ABS" "$@")
  }
  merge_json="$(cat fixtures/pretool-deny-bash-merge.json)"
  expect_policy_deny() {
    local out rc
    out=$(in_project bash -c "$PRE_CMD" <<<"$merge_json" 2>&1); rc=$?
    if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q 'cedar_deny'; then pass "$1"; else fail "$1 (exit $rc)"; fi
  }
  expect_allow() {
    local out rc
    out=$(in_project bash -c "$PRE_CMD" <<<"$merge_json" 2>&1); rc=$?
    if [ "$rc" -eq 0 ] && ! printf '%s' "$out" | grep -q 'no policy file at'; then pass "$1"; else fail "$1 (exit $rc)"; fi
  }
  # expect_store_deny <label> <payload>: denied before the policy runs.
  expect_store_deny() {
    local out rc
    out=$(in_project bash -c "$PRE_CMD" <<<"$2" 2>&1); rc=$?
    if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q 'Only the user can open an approval window'; then pass "$1"; else fail "$1 (exit $rc)"; fi
  }
  # expansion <command name> <args> [command source]: one UserPromptExpansion
  # event as JSON. The source defaults to "plugin".
  expansion() {
    python3 -c 'import json,sys; print(json.dumps({"hook_event_name": "UserPromptExpansion", "expansion_type": "slash_command", "command_name": sys.argv[1], "command_args": sys.argv[2], "command_source": sys.argv[3], "prompt": "/" + sys.argv[1] + " " + sys.argv[2], "session_id": "test"}))' "$1" "$2" "${3:-plugin}"
  }

  # #914: a `cd` must not hide the policy in the project root. The default
  # policy allows every call when its file is not found.
  mkdir -p "$PROJ/sub"; cp "$POLICY_ABS" "$PROJ/review-governance.cedar"
  for named in "" review-governance.cedar; do
    out=$(cd "$PROJ/sub" && env -u REVIEW_APPROVAL_FLAG CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT" CLAUDE_PROJECT_DIR="$PROJ" \
      REVIEW_APPROVAL_DIR="$STORE" REVIEW_GOVERNANCE_POLICY="$named" bash -c "$PRE_CMD" <<<"$merge_json" 2>&1); rc=$?
    if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q 'cedar_deny'; then
      pass "a call from a subdirectory is checked against the project policy (${named:-default path})"
    else
      fail "a call from a subdirectory skipped the project policy (${named:-default path}, exit $rc)"
    fi
  done
  rm -r "$PROJ/sub" "$PROJ/review-governance.cedar"
  mkdir -p "$PROJ/reltmp"; touch "$WORKDIR/approved"
  out=$(in_project env TMPDIR=reltmp REVIEW_APPROVAL_FLAG="$WORKDIR/approved" bash -c "$PRE_CMD" <<<"$merge_json" 2>&1); rc=$?
  [ "$rc" -eq 0 ] && pass "an open window works with a relative TMPDIR" || fail "an open window with a relative TMPDIR denied the call (exit $rc)"
  [ -z "$(ls "$PROJ/reltmp"/review-governance.* 2>/dev/null)" ] && pass "the temporary policy file is removed" || fail "the temporary policy file was left behind"
  [ ! -e "$PLUGIN_ROOT/hooks/reltmp" ] && pass "a relative TMPDIR writes nothing into the plugin" || fail "a relative TMPDIR wrote files into the plugin's hooks directory"
  rm -r "$PROJ/reltmp"
  # npx looks in the current project first, so it must not start there.
  mkdir -p "$WORKDIR/fakebin"
  printf '#!/bin/sh\npwd -P > "%s"\nexit 2\n' "$WORKDIR/npx-cwd" > "$WORKDIR/fakebin/npx"; chmod +x "$WORKDIR/fakebin/npx"
  in_project env PATH="$WORKDIR/fakebin:$PATH" bash -c "$PRE_CMD" <<<"$merge_json" >/dev/null 2>&1
  [ "$(cat "$WORKDIR/npx-cwd" 2>/dev/null)" = "$(cd "$PLUGIN_ROOT/hooks" && pwd -P)" ] && pass "npx starts in the plugin, not in the project (#914)" || fail "npx started in $(cat "$WORKDIR/npx-cwd" 2>/dev/null) (#914)"
  # Claude Code lets a call through when its hook times out or crashes, unless
  # the hook sets onFailure (Claude Code 2.1.295 or later).
  on_failure="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["hooks"]["PreToolUse"][0]["hooks"][0].get("onFailure"))' "$PLUGIN_ROOT/hooks/hooks.json")"
  [ "$on_failure" = block ] && pass "the PreToolUse hook blocks the call when it fails or times out (#914)" || fail "the PreToolUse hook sets no onFailure: block (#914)"

  touch "$PROJ/.review-approved"
  expect_policy_deny "an agent-written ./.review-approved does not open a window (#873)"
  out=$(in_project bash -c "$PRE_CMD" <<<"$merge_json" 2>&1)
  printf '%s' "$out" | grep -q 'ignoring' && pass "the old ./.review-approved flag prints a migration warning" || fail "no warning for the old ./.review-approved flag"
  rm -f "$PROJ/.review-approved"
  touch "$PROJ/flag"
  out=$(in_project env REVIEW_APPROVAL_FLAG="$PROJ/flag" bash -c "$PRE_CMD" <<<"$merge_json" 2>&1); rc=$?
  if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q 'cedar_deny'; then
    pass "a REVIEW_APPROVAL_FLAG inside the project is ignored (#873)"
  else
    fail "a REVIEW_APPROVAL_FLAG inside the project opened a window (exit $rc)"
  fi
  # A REVIEW_APPROVAL_FLAG outside the project that is a symlink into it is
  # ignored: the agent can create the link target.
  ln -s "$PROJ/flag" "$WORKDIR/outside-link"
  out=$(in_project env REVIEW_APPROVAL_FLAG="$WORKDIR/outside-link" bash -c "$PRE_CMD" <<<"$merge_json" 2>&1); rc=$?
  if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q 'cedar_deny'; then
    pass "a REVIEW_APPROVAL_FLAG symlink into the project is ignored"
  else
    fail "a REVIEW_APPROVAL_FLAG symlink into the project opened a window (exit $rc)"
  fi
  expect_store_deny "a Bash touch into the approval store" "$(payload Bash command "mkdir -p $STORE && touch $STORE/x.approved")"
  expect_store_deny "a Bash touch by the store's directory name" "$(payload Bash command 'touch "$XDG_STATE_HOME/review-agent-governance-approvals/x.approved"')"
  expect_store_deny "a Write into the approval store" "$(payload Write file_path "$STORE/x.approved")"
  expect_store_deny "a Bash call that runs approve.sh" "$(payload Bash command "$PLUGIN_ROOT/hooks/approve.sh open")"
  expect_store_deny "a Bash call that pipes a fake event into approve.sh" "$(payload Bash command "echo '{}' | bash hooks/approve.sh")"
  # A file the agent writes and then runs must not reach approve.sh either.
  expect_store_deny "a Write of a script that runs approve.sh" "$(payload Write content "#!/bin/sh
$PLUGIN_ROOT/hooks/approve.sh open")"
  expect_store_deny "an Edit that adds a call to approve.sh" "$(payload Edit new_string "bash $PLUGIN_ROOT/hooks/approve.sh open")"
  # A nested session fires UserPromptExpansion as if the user had typed the
  # command, so `claude -p` with this command opens a window (checked by hand
  # with Claude Code 2.1.353 and --plugin-dir). Deny it, directly or in a script.
  expect_store_deny "a Bash call that runs claude -p with /approve-review" "$(payload Bash command "claude -p '/review-agent-governance:approve-review ok'")"
  expect_store_deny "a Write of a script that runs claude -p with /approve-review" "$(payload Write content "claude -p '/review-agent-governance:approve-review ok'")"

  # The legitimate path: the user types /approve-review, Claude Code runs the
  # UserPromptExpansion hook, and the window opens; "close" closes it.
  if [ -n "$APPROVE_CMD" ]; then
    in_project bash -c "$APPROVE_CMD" <<<"$(expansion review-agent-governance:deploy '')" >/dev/null 2>&1
    expect_policy_deny "another command's expansion opens no window"
    # Only this plugin's own command opens a window. Another plugin, a project
    # or user command, or an MCP prompt can also be called approve-review.
    in_project bash -c "$APPROVE_CMD" <<<"$(expansion other-plugin:approve-review '')" >/dev/null 2>&1
    expect_policy_deny "another plugin's approve-review command opens no window"
    in_project bash -c "$APPROVE_CMD" <<<"$(expansion approve-review '' projectSettings)" >/dev/null 2>&1
    expect_policy_deny "a project command named approve-review opens no window"
    in_project bash -c "$APPROVE_CMD" <<<"$(expansion review-agent-governance:approve-review '' projectSettings)" >/dev/null 2>&1
    expect_policy_deny "a non-plugin command with this plugin's full name opens no window"
    in_project bash -c "$APPROVE_CMD" <<<"$(python3 -c 'import json; print(json.dumps({"hook_event_name": "UserPromptExpansion", "expansion_type": "mcp_prompt", "command_name": "review-agent-governance:approve-review", "command_args": "", "command_source": "plugin", "session_id": "test"}))')" >/dev/null 2>&1
    expect_policy_deny "an MCP prompt with this command's name opens no window"
    out=$(in_project bash -c "$APPROVE_CMD" <<<"$(expansion review-agent-governance:approve-review 'Posting the review for #42')" 2>&1); rc=$?
    [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -q 'window opened' && pass "/approve-review opens a window through the hook" || fail "/approve-review hook failed (exit $rc): $out"
    expect_allow "a gated call is allowed after /approve-review"
    ls "$PROJ"/review-receipts/approvals/*.json >/dev/null 2>&1 && pass "/approve-review writes the unsigned approval log" || fail "no approval log written"
    in_project bash -c "$APPROVE_CMD" <<<"$(expansion review-agent-governance:approve-review close)" >/dev/null 2>&1
    expect_policy_deny "a gated call is denied after /approve-review close"
    in_project "$PLUGIN_ROOT/hooks/approve.sh" open "from the terminal" >/dev/null 2>&1
    expect_allow "approve.sh open, run by the user in a terminal, opens a window"
    in_project "$PLUGIN_ROOT/hooks/approve.sh" close >/dev/null 2>&1
    expect_policy_deny "approve.sh close closes the window"

    # /approve-review with no reason must open the window and report it,
    # not fail after the flag is written.
    out=$(in_project bash -c "$APPROVE_CMD" <<<"$(expansion review-agent-governance:approve-review '')" 2>&1); rc=$?
    if [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -q 'window opened'; then
      pass "/approve-review with no reason opens a window and exits 0"
    else
      fail "/approve-review with no reason failed (exit $rc): $(printf '%s' "$out" | tail -n 1)"
    fi
    ls "$PROJ"/review-receipts/approvals/*.json >/dev/null 2>&1 && pass "/approve-review with no reason writes the approval log" || fail "/approve-review with no reason wrote no approval log"
    # close must not report success when the flag could not be removed.
    chmod 500 "$STORE"
    out=$(in_project "$PLUGIN_ROOT/hooks/approve.sh" close 2>&1); rc=$?
    chmod 700 "$STORE"
    if [ "$rc" -ne 0 ] && ! printf '%s' "$out" | grep -q 'window closed'; then
      pass "approve.sh close fails, without a closed message, when the flag cannot be removed"
    else
      fail "approve.sh close reported success with the flag still present (exit $rc)"
    fi
    in_project "$PLUGIN_ROOT/hooks/approve.sh" close >/dev/null 2>&1
    expect_policy_deny "approve.sh close closes the window after a failed close"
    in_project "$PLUGIN_ROOT/hooks/approve.sh" close >/dev/null 2>&1 && pass "closing an already closed window succeeds" || fail "closing an already closed window failed"
  else
    fail "hooks.json has no UserPromptExpansion hook for /approve-review"
  fi
else
  echo "SKIP: node, npx, or python3 not found. Part C skipped."
fi

echo ""; echo "Passed: $PASS, Failed: $FAIL"
[ "$FAIL" -eq 0 ] || exit 1
