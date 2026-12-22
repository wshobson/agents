# Cedar policy for the signed audit trail recipe

The example `./protect.cedar` for Step 2 of the recipe. protect-mcp 0.7
evaluates each tool call against it before the tool runs.

```cedar
// protect-mcp >= 0.7 evaluates each call as Action::"MCP::Tool::call" on
// Tool::"<name>", with the tool input at context.input.

// Allow all read-oriented tools by default.
permit (principal, action == Action::"MCP::Tool::call", resource) when {
    resource == Tool::"Read" || resource == Tool::"Glob" ||
    resource == Tool::"Grep" || resource == Tool::"WebSearch"
};

// Allow Bash commands from a safe list only (prefix match; git limited to
// read subcommands). Package-manager and build permits (npm, pnpm, yarn,
// make) run arbitrary code, so they are only as safe as the project's scripts.
permit (principal, action == Action::"MCP::Tool::call", resource == Tool::"Bash") when {
    context has input && context.input has command &&
    (context.input.command like "git status*" || context.input.command like "git diff*" ||
     context.input.command like "git log*" || context.input.command like "git show*" ||
     context.input.command like "npm*" ||
     context.input.command like "pnpm*" || context.input.command like "yarn*" ||
     context.input.command like "ls*" || context.input.command like "cat*" ||
     context.input.command like "pwd*" || context.input.command like "echo*" ||
     context.input.command like "test*" || context.input.command like "make*")
};

// Explicit deny on destructive commands. Cedar deny is authoritative.
// Substring matching on shell commands is best-effort.
forbid (principal, action == Action::"MCP::Tool::call", resource == Tool::"Bash") when {
    context has input && context.input has command &&
    (context.input.command like "*rm -rf*" || context.input.command like "*dd if=*" ||
     context.input.command like "*mkfs*" || context.input.command like "*shred*")
};

// No chaining, `$` expansion, redirection, or file output, so a permitted
// prefix cannot carry a second command, read a secret such as
// `echo "$API_TOKEN"`, or write a file (`git diff --output`). `&` also covers
// `&&` and denies `2>&1`, `$` covers `$(`, and `<` covers input redirects,
// `<(` and `<<`, which suits a strict allow list.
forbid (principal, action == Action::"MCP::Tool::call", resource == Tool::"Bash") when {
    context has input && context.input has command &&
    (context.input.command like "*;*" || context.input.command like "*&*" ||
     context.input.command like "*|*" || context.input.command like "*$*" ||
     context.input.command like "*`*" || context.input.command like "*>*" ||
     context.input.command like "*<*" || context.input.command like "*\n*" ||
     context.input.command like "*--output*")
};

// Restrict writes to the project's source folder (Claude Code passes
// absolute paths).
// `like` matches the raw string, so it is not a path containment check:
// the forbid rejects `..` segments.
permit (principal, action == Action::"MCP::Tool::call", resource) when {
    (resource == Tool::"Write" || resource == Tool::"Edit") &&
    context has input && context.input has file_path &&
    context.input.file_path like "/path/to/project/src/*"
};
forbid (principal, action == Action::"MCP::Tool::call", resource) when {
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
```

Seven rules:

- Read-oriented tools always allowed
- `Bash` allowed for safe command patterns (`git status`, `npm`, etc.)
- `Bash rm -rf` and similar destructive commands explicitly denied
- Shell chaining, substitution, redirection, and `--output` explicitly denied
- Writes allowed only in the project's `src` folder (its path prefix)
- Writes through a `..` path segment explicitly denied
- Reading the signing key, and changing the policy or `.claude/`, explicitly denied

Cedar `forbid` rules take precedence over `permit` rules, so destructive
commands cannot be bypassed by a later permissive rule.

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
