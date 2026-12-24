# Safety rules for plugin content

Agents act on the text of a skill and run the scripts it points to, so we review
that text like code. These rules cover everything under `plugins/` and are part of
the rules in [CONTRIBUTING.md](../CONTRIBUTING.md).

- **Nothing hidden.** No invisible characters, encoded or minified code, binary
  files, or bundled packages such as a `node_modules` folder.
- **Skills only in `plugins/`.** Installers such as `npx skills` also offer skills
  from other folders, such as `skills/` and `.claude/skills/`. Don't add settings
  that start a command for someone who opens this repository, such as `.mcp.json`
  or `.vscode/`.
- **The user stays informed.** No instruction to install, run, send, or skip
  something without telling the user, and none to ignore other instructions.
- **Fixed sources.** Name an exact version or commit for anything that a hook,
  a script, or a step downloads and runs, such as an `npx` package or a GitHub
  action. Normal dependencies in an example app don't need one. Don't pipe a
  download into a shell. Don't tell the agent to follow instructions from a web
  page that can change. Link the vendor's own documentation.
- **Scripts do what the skill says.** A script reads and sends only what its
  stated purpose needs, and reports its errors.
- **Disclose what runs by itself.** Hooks, MCP and LSP servers, monitors, `bin/`
  commands, and pre-approved shell access (`allowed-tools: Bash`) need a reason
  in the PR description. A maintainer adds each one to `REVIEWED` in
  `tools/check_plugin_safety.py`, and reviews it again when its content changes.

## How we check

- `make check-safety` runs `tools/check_plugin_safety.py`, which looks for known
  signs of an attack. CI runs it on every pull request.
- Reviewers apply the same rules to what a script can't detect. A pass from the
  script doesn't prove that a plugin is safe.
- If the check reports something that a plugin needs, explain why in the pull
  request. Don't edit `REVIEWED` yourself.
- Teaching content can show an attack in order to explain or prevent it.
