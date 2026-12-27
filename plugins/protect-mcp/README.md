# protect-mcp

Cedar policy enforcement + Ed25519 signed receipts for every Claude Code tool call.

[![npm version](https://img.shields.io/npm/v/protect-mcp)](https://www.npmjs.com/package/protect-mcp)
[![Downloads](https://img.shields.io/npm/dm/protect-mcp)](https://www.npmjs.com/package/protect-mcp)
[![License](https://img.shields.io/badge/license-MIT-blue)](../../LICENSE)

The first Claude Code plugin that enforces declarative authorization policies
and produces cryptographically verifiable audit trails. Every tool call is
evaluated against a Cedar policy, every tool call that runs gets an
Ed25519-signed receipt, and every receipt is verifiable offline by anyone
with the public key.

## What You Get

- **Cedar policy enforcement** — Block tool calls that violate your rules before they execute. Cedar is AWS's open authorization engine, formally verified.
- **Ed25519 signed receipts**: every tool call that runs produces a tamper-evident receipt, signed with RFC 8032 Ed25519 over RFC 8785 JCS canonical bytes.
- **Receipts file**: receipts are appended to `./receipts/receipts.jsonl`. Modified receipts fail signature verification; linked receipts also expose interior deletion or reordering. A truncated tail and changes to the ordering or membership of an unlinked legacy prefix can go undetected.
- **Offline verification**: `npx @veritasacta/verify@0.11.1 --replay-chain` with the public key needs no vendor lookup or account. `npx` downloads the verifier on first use, and `npx --offline` then runs the copy in npm's cache.

## Quick Start

**Codex on Windows** also needs [Git for Windows](https://git-scm.com/download/win): the hooks run through `hooks/windows.cjs`, which starts Git Bash and denies the call if it cannot.

```bash
# 1. Install this plugin
claude plugin install wshobson/agents/protect-mcp

# 2. Create a Cedar policy file at ./protect.cedar
#    (see skills/protect-mcp-setup/SKILL.md for examples)

# 3. Create the signing key once (protect-mcp 0.32.5 sign does not create it).
#    Installing the plugin already registers the hooks. An existing key is
#    never replaced. To rotate it, move the key and receipts.jsonl to a secure archive first.
if [ ! -e ./protect-mcp.key ]; then
  d=$(mktemp -d) && (cd / && npx protect-mcp@0.32.5 init --dir "$d") && mv "$d/keys/gateway.json" ./protect-mcp.key
fi
chmod 600 ./protect-mcp.key
echo "/protect-mcp.key" >> .gitignore

# 4. Run Claude Code normally — every tool call is now policy-evaluated
#    and produces a signed receipt in ./receipts/
```

## What's Included

```
plugins/protect-mcp/
├── skills/protect-mcp-setup/SKILL.md     — Full setup and usage guide
├── agents/policy-enforcer.md              — Cedar policy author (Opus)
├── agents/receipt-verifier.md             — Chain verification expert (Sonnet)
├── commands/verify-receipt.md             — /verify-receipt <path>
├── commands/audit-chain.md                — /audit-chain [--last N]
└── hooks/hooks.json                       — PreToolUse + PostToolUse hooks
```

## How It Works

```
┌─────────────────────────────────────────────┐
│        Claude Code tool call                │
│   (Bash, Edit, Write, Read, WebFetch...)    │
└────────────────┬────────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────────┐
│  PreToolUse hook → Cedar policy evaluation  │
│                                             │
│  permit / forbid based on:                  │
│    - principal (the agent)                  │
│    - action (the tool)                      │
│    - resource (the target)                  │
│    - context (command patterns, paths, etc) │
│                                             │
│  Cedar deny → exit 2, tool blocked          │
│  Cedar permit → tool executes               │
└────────────────┬────────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────────┐
│         Tool executes (or doesn't)          │
└────────────────┬────────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────────┐
│  PostToolUse hook → Ed25519 signed receipt  │
│                                             │
│  Receipt: payload + signature               │
│    - payload.tool_name and decision         │
│    - payload.request_id and issued_at       │
│    - signature over canonical payload       │
│    - signed public key and hash link to     │
│      the previous receipt                   │
│                                             │
│  Appended to ./receipts/receipts.jsonl      │
└─────────────────────────────────────────────┘
```

### Known limits

- `npx` runs protect-mcp from npm's cache in `~/.npm/_npx`. An agent that can
  write there can replace the evaluator and the signer, so don't add `~/.npm`
  to the folders the sandbox may write to.
- `npx` installs the newest matching version of each dependency. To skip
  versions published in the last week, set `min-release-age=7` in `~/.npmrc`
  (npm 11.10 or later).

## Example Cedar Policy

```cedar
// Allow read-only tools. One rule can cover several tools: leave `resource`
// open in the scope and compare it in `when`.
permit (
    principal,
    action == Action::"MCP::Tool::call",
    resource
) when {
    resource == Tool::"Read" || resource == Tool::"Glob" || resource == Tool::"Grep"
};

// Writes and edits only in the project's source folder. Claude Code passes
// absolute paths, so match your project's path, not "./*". `like` matches the raw
// string, so it is not a path containment check: the forbid rejects `..`.
permit (
    principal,
    action == Action::"MCP::Tool::call",
    resource
) when {
    (resource == Tool::"Write" || resource == Tool::"Edit") &&
    context has input && context.input has file_path &&
    context.input.file_path like "/path/to/project/src/*"
};

forbid (
    principal,
    action == Action::"MCP::Tool::call",
    resource
) when {
    (resource == Tool::"Write" || resource == Tool::"Edit") &&
    context has input && context.input has file_path &&
    (context.input.file_path like "*/../*" || context.input.file_path like "*/..")
};

// Protect the gate itself: no reading the signing key, and no changing the
// policy or Claude's settings.
forbid (principal, action == Action::"MCP::Tool::call", resource) when {
    context has input &&
    ((context.input has file_path &&
      (context.input.file_path like "*protect-mcp.key*" ||
       (resource != Tool::"Read" &&
        (context.input.file_path like "*protect.cedar*" ||
         context.input.file_path like "*/.claude/*")))) ||
     (context.input has path && context.input.path like "*protect-mcp.key*") ||
     (context.input has glob && context.input.glob like "*.key*") ||
     (context.input has command &&
      (context.input.command like "*protect-mcp.key*" ||
       context.input.command like "*protect.cedar*" ||
       context.input.command like "*.claude*")))
};

// Never allow destructive shell commands. Substring patterns also catch
// `cd x && rm -rf y`, but matching shell commands as strings is best-effort:
// a determined rewording can still get through.
forbid (
    principal,
    action == Action::"MCP::Tool::call",
    resource == Tool::"Bash"
) when {
    context has input && context.input has command &&
    (context.input.command like "*rm -rf*" ||
     context.input.command like "*dd if=*" ||
     context.input.command like "*mkfs*" ||
     context.input.command like "*shred*")
};
```

The sample denies direct reads of `protect-mcp.key` and direct changes to
`protect.cedar` and `.claude/`. These gaps remain:

- A search over the whole project can still show the contents of the key file.
- Shell commands are matched as text, so a permitted `cat *.key` still prints the
  key. A permitted `npm`, `node`, `python` or `make` can read or change any file.
- `like` is case-sensitive. On a file system that ignores case, another spelling
  of a name gets past the rule, so permit writes only in the folders the agent
  needs.

For stronger protection, keep both files outside the project and set
`PROTECT_MCP_POLICY` and `PROTECT_MCP_KEY` to their absolute paths. Keep the
file names, because the rule matches on them.

Ask the `policy-enforcer` agent to help you author policies for your
project's threat model.

## Verification

Every receipt can be verified by any party, offline, with the `publicKey`
value from `./protect-mcp.key`:

```bash
PUB=$(node -p 'JSON.parse(require("fs").readFileSync("./protect-mcp.key")).publicKey')
# npx runs programs from node_modules in the current folder and its parents first.
# Start it in /, because the agent can write in the project and in /tmp.
(cd / && npx @veritasacta/verify@0.11.1 --replay-chain "$OLDPWD/receipts/receipts.jsonl" --key "$PUB")
# Exit 0 = every receipt verified
# Exit 1 = a receipt failed (tampered, wrong key, or malformed line)
# Exit 2 = the file could not be read
```

The verifier detects broken links between surviving receipts, including
interior deletion or reordering. A truncated tail and deletion or reordering
within the legacy portion of a mixed log can go undetected. Editing signed
contents still fails signature verification. Keep an externally retained
checkpoint or copy to check completeness.

Use the `receipt-verifier` agent for help interpreting verification failures.

## Standards

- **Ed25519** — [RFC 8032](https://datatracker.ietf.org/doc/html/rfc8032)
- **JCS** — [RFC 8785](https://datatracker.ietf.org/doc/html/rfc8785)
- **Cedar** — [AWS's open authorization engine](https://www.cedarpolicy.com/)
- **IETF Internet-Draft** — [draft-farley-acta-signed-receipts](https://datatracker.ietf.org/doc/draft-farley-acta-signed-receipts/)

## Related

- **npm**: [protect-mcp](https://www.npmjs.com/package/protect-mcp)
- **Verification CLI**: [@veritasacta/verify](https://www.npmjs.com/package/@veritasacta/verify)
- **Cedar integration**: Contributor to [cedar-policy/cedar-for-agents](https://github.com/cedar-policy/cedar-for-agents) (PR #64 merged)
- **Microsoft AGT**: Integrated in [microsoft/agent-governance-toolkit](https://github.com/microsoft/agent-governance-toolkit) (PR #667 merged)
- **Source**: [github.com/ScopeBlind/scopeblind-gateway](https://github.com/ScopeBlind/scopeblind-gateway)
- **Protocol docs**: [veritasacta.com](https://veritasacta.com)

## License

MIT. See [LICENSE](../../LICENSE).

## Upgrading an existing installation

Update the installed plugin, then restrict the existing signing key to its
owner before the next session (use your configured key path if overridden):

```bash
chmod 600 ./protect-mcp.key
```

Updating the plugin doesn't change your `protect.cedar`. If you copied an older
sample, add the rule marked "Protect the gate itself" from the [example policy](#example-cedar-policy), and limit
`Write` and `Edit` to the folders the agent needs. Keep your own rules.

Keep the existing key and receipts; the setup command does not replace the key.
New keys use `protect-mcp@0.32.5 init`, which no longer sends the older
initializer's opt-out installation ping.

## Disclosure

Tom Farley maintains `protect-mcp` (MIT) and `@veritasacta/verify`
(Apache-2.0) and runs ScopeBlind, which publishes both and sells separate
paid services. These plugin instructions use the local `init`, `evaluate`,
and `sign` commands and offline verifier, fetched from npm; they do not
recommend or call those paid services. Cedar CLI validation is optional.
