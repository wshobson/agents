# review-agent-governance

Require a human approval signal before an AI agent can post PR reviews,
comments, merges, or writes to CI configuration. Built on
[`protect-mcp`](https://www.npmjs.com/package/protect-mcp) + Cedar, with
every tool call that runs producing an Ed25519-signed receipt that verifies
offline.

## The failure mode this addresses

AI agents that post to review surfaces (PR comments, approvals, merges,
CI workflow edits) can take actions that affect other contributors,
regulated systems, and the integrity of the codebase itself. When the
agent hallucinates, mis-reads context, or is tricked into acting
incorrectly, the damage is immediate and visible: bogus reviews show up
under a real account, merges happen that should not, workflow files get
rewritten.

This is not a hypothetical. Review bots have posted mass hallucinated
review comments, approved PRs they should not have approved, and edited
workflow files in ways that compromised other security controls. The
pattern is common enough to name: an automated agent is given scope to
act on review surfaces, and the lack of a human gate at the moment of
action is what turns a localized bug into a public incident.

## What the plugin does

Two hooks run around every Claude Code tool call:

1. **`PreToolUse`** evaluates a Cedar policy (`./review-governance.cedar`)
   that forbids review-surface actions. While a human approval flag exists
   outside the project, it evaluates the policy without those review rules, so
   your other rules still apply. Cedar deny means the tool call exits with
   code 2 and Claude Code blocks it.

2. **`PostToolUse`** signs an Ed25519 receipt for each tool call that ran
   and appends it to `./review-receipts/receipts.jsonl`. A denied call
   never runs, so it gets no receipt.

A third hook, **`UserPromptExpansion`**, opens and closes approval windows.
It runs when the user types `/approve-review`, not for the agent's tool
calls, and it writes the flag outside the project. It also runs in a nested
`claude -p` session that the agent starts from Bash; see the limits below.
The window covers the whole project, has no expiry, and is shared by every
Claude Code session in the project until someone types
`/approve-review close`. See
[Opening an approval window](#opening-an-approval-window).

## What gets gated

The default policy forbids (unless approved):

- **`gh pr review`, `gh pr comment`, `gh pr merge`, `gh pr close`, `gh pr edit`**
- **`gh issue comment`, `gh issue close`, `gh issue edit`**
- **`gh release create`, `gh release edit`**
- **`gh api` calls that can write**: any call with `graphql`, `-X` /
  `--method`, or `-f` / `-F` / `--field` / `--raw-field` / `--input`
  (including attached forms such as `-fbody=x`). This is conservative:
  GraphQL queries and parameterized GETs (`-X GET -f q=...`) are blocked too,
  because a command string cannot prove the request is a read. Open an
  approval window for them. Plain `gh api repos/o/r/pulls` reads pass.
- **GitLab equivalents** (`glab mr comment`, `glab mr approve`, `glab mr merge`, `glab issue comment`)
- **`git push` naming `main`, `master`, `release`, or `production`** as a whole
  word (`origin main`, `HEAD:main`, `refs/heads/main`), so `maintenance` or
  `fix-release-notes` pass
- **Force pushes to any branch** (`--force`, `--force-with-lease`, `-f`,
  `--mirror`, or a `+`-prefixed refspec such as `+feature`)
- **Chained or quoted pushes**: a `git push` that also contains `;`, `&`,
  `|`, a newline, a backtick, `$`, `<`, a quote, or a parenthesis, such as
  `git push origin main; true`, `git push origin "main"`, or
  `(git push origin main)`. This is conservative: a push with `2>&1` or a
  push option such as `git push -o "ci.skip"` also needs an approval window.
- **Remote branch deletes** (`--delete`, `-d`, `--prune`, or
  `git push origin :feature`) and **`git push --all`**, which updates `main`
  without naming it
- **Writes and edits to `.github/workflows/`, `.github/CODEOWNERS`, `.gitlab-ci.yml`, `.circleci/config.yml`, `buildkite/pipeline.yml`**
- **The same actions through the GitHub MCP server**, whatever name the server
  has in your configuration:
  - tools that merge, close, edit, review, or comment on a pull request,
    issue, or discussion, such as `merge_pull_request`,
    `pull_request_review_write`, and `add_issue_comment`
  - `create_or_update_file`, `push_files`, and `delete_file` on `main`,
    `master`, `release`, or `production`, or on one of the CI paths above
  - tools that dismiss a security alert or create a repository ruleset

Everything else passes through. This plugin is focused on the review
surface; use it alongside [protect-mcp](../protect-mcp/) if you want
general tool-call policy enforcement.

### Known limits

Matching shell commands as strings is best-effort: the rules use substring
patterns such as `*gh *pr merge*`, which also catch `cd x && gh pr merge 1`,
`env gh ...`, `/usr/bin/gh ...`, and `gh -R o/r pr merge 1`, but a determined
rewording (a tab or extra spaces between `pr` and `merge`, a gh alias, `curl`
against the API, or a Bash redirect into `.github/workflows/`) can still get
through. They can also over-match, for example `echo gh pr merge`; open an
approval window for those. Other limits:

- A `REVIEW_GOVERNANCE_POLICY` that names a file that does not exist denies
  every tool call, even while an approval window is open: the window waives
  the review rules, not this check. With the variable unset
  and no `review-governance.cedar` in the project root, the policy
  check is skipped and the hook prints a warning. A relative path is resolved against
  the project root, not the directory the agent is in.
- A hook that times out or crashes blocks the call only on Claude Code 2.1.295
  or later, which reads `"onFailure": "block"` in `hooks/hooks.json`. Older
  versions let the call through.
- A bare `git push` is allowed. The evaluator sees only the command string,
  not the upstream branch it pushes to.
- Force and delete flags are matched alone, when a bundle starts with `-f`,
  or in two-letter bundles such as `-uf` or `-df`. A longer bundle is matched
  only when it starts with `-f` or one of those pairs (`-fuv` and `-qdf` are,
  `-uvf` is not), because Cedar `like` has no character classes.
- `gh pr create` and `gh issue create` are not gated on purpose: opening a PR
  or an issue is how an agent hands work to a human. The same goes for
  `create_pull_request`, `create_issue`, and `issue_write` with
  `method: "create"` on the GitHub MCP server.
- MCP tools are matched by tool name. The names come from the GitHub MCP server
  v2.4.2, with its optional tools, and the older
  `@modelcontextprotocol/server-github`. A tool that is renamed later, or that
  runs shell commands for the agent, can get through. Other write tools of the
  GitHub MCP server pass, such as `actions_run_trigger`, `label_write`, and
  `delete_repository`. So do tools of other services, such as GitLab or Slack,
  unless the name matches: `update_issue` in an issue tracker is gated too.
  See [Writing a rule for an MCP tool](#writing-a-rule-for-an-mcp-tool).
- The path rules for MCP tools see all the files of a call as one text. A
  pattern can match across two paths, such as `.github/dependabot.yml` and
  `docs/workflows/a.md`, so a harmless `push_files` call can need approval.
- `WebFetch` is not gated. Claude Code's WebFetch tool only issues GET
  requests, so it cannot post a review, comment, or webhook message.
- Path patterns are case-sensitive, so on a case-insensitive file system a
  write to `.GITHUB/workflows/` is not matched.
- The approval flag is out of the agent's reach only as far as the agent's
  writes are confined to the project: Claude Code's sandbox (opt-in), or
  permission prompts for Write and Edit outside it. The hook also denies tool
  calls that name the approval directory or the flag, and Bash, Write, Edit,
  MultiEdit and NotebookEdit calls that name `approve.sh` or
  `approve-review`, but that is string matching. It covers a script the
  agent writes and then runs, and a nested
  `claude -p '/review-agent-governance:approve-review'`, which fires the
  `UserPromptExpansion` hook as if the user had typed the command. Unsandboxed
  Bash that spells either name another way (a glob, a variable built in
  pieces, a prompt read from a file the agent did not write with these tools)
  can still open a window. The match also over-matches: any such call that
  contains either name is denied, even an unrelated script or a doc edit, and
  even inside an open window.
- The policy file itself sits in the project, so the agent can rewrite or
  delete `./review-governance.cedar`. With `REVIEW_GOVERNANCE_POLICY` unset
  and no policy file, every call is allowed.
- `npx` runs protect-mcp from npm's cache in `~/.npm/_npx`. An agent that can
  write there can replace the evaluator, so don't add `~/.npm` to the folders
  the sandbox may write to. `npx` also installs the newest matching version of
  each dependency. To skip versions published in the last week, set
  `min-release-age=7` in `~/.npmrc` (npm 11.10 or later).

## Installation

**Codex on Windows** also needs [Git for Windows](https://git-scm.com/download/win): the hooks run through `hooks/windows.cjs`, which starts Git Bash and denies the call if it cannot.

```bash
claude plugin install wshobson/agents/review-agent-governance
```

Copy the default policy into your project:

```bash
cp .claude/plugins/review-agent-governance/policies/review-agent-governance.cedar \
   ./review-governance.cedar
```

Then either:

- **(Recommended)** keep hooks active for every session and open approval
  windows explicitly before review actions, or
- Set `REVIEW_APPROVAL_FLAG=./never-approve` to disable the approval bypass
  (forces every review action through Cedar). A flag inside the project is
  never honoured, so no window can open.

## Opening an approval window

### Slash command (from inside Claude Code)

```
/approve-review "Posting the code review for #123"
# Let the agent perform the approved action
/approve-review close
```

When you type the command, Claude Code runs the plugin's
`UserPromptExpansion` hook (`hooks/approve.sh`). It writes a flag for this
project under
`${XDG_STATE_HOME:-~/.local/state}/review-agent-governance-approvals/`,
named after a hash of the project path, records the reason, and appends a
JSON entry under `./review-receipts/approvals/`. The event does not fire
for the agent's tool calls. It does fire in a nested `claude -p` session, so
an agent with unsandboxed Bash could open a window by starting one; the hook
denies Bash and file writes that name `approve-review`, which is
best-effort (see the limits above).

The PreToolUse hook:

- honours the flag only if it is outside the project directory, so a
  `./.review-approved` that the agent writes does nothing;
- denies any tool call that names the approval directory or the flag, and
  any Bash, Write, Edit, MultiEdit or NotebookEdit call that names
  `approve.sh` or `approve-review`.

Set `REVIEW_APPROVAL_DIR` to keep flags somewhere else; give it a
distinctive name, because the hook matches it in tool input.
`REVIEW_APPROVAL_FLAG` still names one exact flag file, and is ignored when
it points inside the project.

### What a window lifts

A window lifts only the review rules. The hook still evaluates the rest of
your policy, so a rule of your own, or a call that no `permit` matches, denies
as it does without a window. A review rule is:

- a `forbid` that is also in the shipped policy, whatever its comments and
  whitespace; or
- a `forbid` annotated `@approval("review")`.

Annotate the review rules you write, and any shipped rule you edit, or they
keep denying inside a window:

```cedar
@approval("review")
forbid (
    principal,
    action == Action::"MCP::Tool::call",
    resource == Tool::"Bash"
) when {
    context has input && context.input has command &&
    context.input.command like "*linear *"
};
```

### Writing a rule for an MCP tool

For a call to `mcp__<server>__<tool>`, the hook gives the policy two extra
values. `context.mcp_tool` is the tool name without the server, and
`context.mcp_paths` holds the file paths in the call, one per line. The hook
sets both, so an argument with the same name has no effect. For example, this rule gates a tool that
the default policy allows:

```cedar
@approval("review")
forbid (
    principal,
    action == Action::"MCP::Tool::call",
    resource
) when {
    context has mcp_tool && context.mcp_tool == "delete_repository"
};
```

To gate a tool on one server only, use its full name instead:
`resource == Tool::"mcp__github__delete_repository"`.

### From a terminal

If your Claude Code has no `UserPromptExpansion` event, open and close the
window from your own terminal, in the project root:

```bash
"<plugin root>/hooks/approve.sh" open "Posting the code review for #123"
"<plugin root>/hooks/approve.sh" close
```

**Important note on the approval log:** entries under
`./review-receipts/approvals/*.json` are **plain JSON records, not signed
receipts**. They do not flow through `protect-mcp sign`, so
`@veritasacta/verify` does not cover them. The approval log is
operator-trust; it records what the human intended to approve but can be
edited after the fact without detection.

What is signed and tamper-evident: the `PostToolUse` receipts in
`./review-receipts/receipts.jsonl`, one for each tool call that ran. Verify
them with the public key from `./review-governance.key`:

```bash
PUB=$(node -p 'JSON.parse(require("fs").readFileSync("./review-governance.key")).publicKey')
# npx runs programs from node_modules in the current folder and its parents first.
# Start it in /, because the agent can write in the project and in /tmp.
(cd / && npx @veritasacta/verify@0.11.1 --replay-chain "$OLDPWD/review-receipts/receipts.jsonl" --key "$PUB")
```

To add a signed record of an approval, emit a separate receipt. protect-mcp
0.32.5 receives only the name `approve-review` here, not the approval reason:

```bash
(cd / && npx protect-mcp@0.32.5 sign --tool approve-review --receipts "$OLDPWD/review-receipts/" --key "$OLDPWD/review-governance.key")
```

### Listing pending or denied actions

```
/list-pending
```

Lists the tool calls that the policy blocked in the current session. A
denied call writes no receipt, so the receipts file cannot show denials.

### A note on what the signed receipts cover

The hook signs the same observation fields for every tool call that ran: the
tool name, `decision: allow`, and `policy_digest: none`. A receipt does not
show whether the approval flag was present, and a denied call has no
receipt. The unsigned approval log shows when a window was opened.

## Example session

An agent working on a PR wants to post a review comment. Without approval:

```
$ agent: gh pr review 42 --comment --body "LGTM"
  → PreToolUse hook runs
  → No approval flag, policy evaluates
  → Cedar: forbid on context.input.command like "*gh *pr review*"
  → Exit 2: Claude Code blocks the tool call
  → PostToolUse does not run, so no receipt is written
```

With approval:

```
> /approve-review "LGTM on #42 after reading the diff"
  → UserPromptExpansion hook writes the flag outside the project
$ agent: gh pr review 42 --comment --body "LGTM"
  → PreToolUse hook runs
  → Approval flag present, policy evaluates without the review rules
  → Cedar: permit, exit 0
  → Tool call proceeds
  → PostToolUse appends a signed receipt (decision=allow)
> /approve-review close
```

The receipts file records only the allowed call. The denied attempt is
visible in the Claude Code session, and the approval log records when the
window was opened.

## Composing with protect-mcp

This plugin focuses on review-surface actions specifically. For general
policy enforcement across all Claude Code tool calls, install
[protect-mcp](../protect-mcp/) alongside it. They compose naturally:

- `protect-mcp` evaluates a general policy (e.g., deny `rm -rf`, restrict
  `Write` to project root) for every tool call
- `review-agent-governance` adds the review-surface gate on top

Both hooks run, and both sign a receipt for each tool call that ran. They
write to different directories (`./receipts/` and `./review-receipts/`)
with different keys, so verify each file with its own public key.

## Why Cedar, why receipts

**Cedar** (AWS's open authorization engine) expresses policy declaratively
and formally. Reviewers read the policy to understand exactly what is
gated without reading code. Policies type-check with `cedar validate`.
Changes to the policy are diffable.

**Ed25519 receipts** (RFC 8032, JCS canonicalization per RFC 8785) provide
tamper-evident evidence that does not depend on the operator. Any party with
the public key can run the `--replay-chain` command above and get an exit
code that shows whether every receipt is authentic. If any receipt was
altered after signing, verification fails with exit 1. New receipts link to
their predecessor via `payload.previousReceiptHash`. The verifier detects
broken links between surviving receipts, including interior deletion or
reordering. A truncated tail and deletion or reordering within the legacy
portion of a mixed log can go undetected. Editing signed contents still fails
signature verification. Keep an externally retained checkpoint or copy to
check completeness.

## Standards

- **Ed25519** (RFC 8032) for receipt signatures
- **JCS** (RFC 8785) for deterministic canonicalization before signing
- **Cedar** (AWS) for declarative, formally verifiable policy evaluation
- **IETF draft** [draft-farley-acta-signed-receipts](https://datatracker.ietf.org/doc/draft-farley-acta-signed-receipts/) for receipt format

## Related

- [`protect-mcp`](../protect-mcp/) — general Cedar + receipt enforcement
  for all Claude Code tool calls
- [`protect-mcp` on npm](https://www.npmjs.com/package/protect-mcp) — the
  runtime this plugin depends on
- [`@veritasacta/verify`](https://www.npmjs.com/package/@veritasacta/verify)
  — offline receipt verification CLI
- [Cedar for AI agents](https://github.com/cedar-policy/cedar-for-agents)

## Upgrading an existing installation

### From 0.3.x to 0.4.0

The default policy now covers the GitHub MCP server. Your project has its own
copy of the policy, so an update of the plugin doesn't add the new rules to it.
Copy rules 8, 9, and 10 from
[the default policy](policies/review-agent-governance.cedar) into your
`review-governance.cedar`, unedited, so that an approval window lifts them.

### From 0.2.x to 0.3.0

`./.review-approved` no longer opens a window, because the agent could create
it itself (#873). The hook ignores it and prints a warning while it exists.
Delete it, and open windows with `/approve-review` or `approve.sh open`. If you
set `REVIEW_APPROVAL_FLAG` to a path inside the project, move it outside or
unset it. `REVIEW_APPROVAL_FLAG=./never-approve` still disables approvals.

A window used to skip the whole policy. It now lifts only the review rules: add
`@approval("review")` to each review rule that you wrote or edited. Unedited
copies of the shipped rules need no change. See
[What a window lifts](#what-a-window-lifts).

### Signing key

Update the installed plugin, then restrict the existing signing key to its
owner before the next session (use your configured key path if overridden):

```bash
chmod 600 ./review-governance.key
```

Keep the existing key and receipts; the setup command does not replace the key.
New keys use `protect-mcp@0.32.5 init`, which no longer sends the older
initializer's opt-out installation ping.

## Disclosure

Tom Farley maintains `protect-mcp` (MIT) and `@veritasacta/verify`
(Apache-2.0) and runs ScopeBlind, which publishes both and sells separate
paid services. These plugin instructions use the local `init`, `evaluate`,
and `sign` commands and offline verifier, fetched from npm; they do not
recommend or call those paid services. Cedar CLI validation is optional.
