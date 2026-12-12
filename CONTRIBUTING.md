# Contributing

<a id="contributing-to-claude-agents"></a>

The repository supports seven coding tools: Claude Code, OpenAI Codex CLI, Cursor, OpenCode, Antigravity CLI, GitHub Copilot, and Pi. Author shared Markdown under `plugins/` in the canonical Claude Code source format. Adapters handle the formats used by other tools.

## Start here

- **[AGENTS.md](AGENTS.md)** — canonical context (table of contents)
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — top-level architectural map
- **[docs/authoring.md](docs/authoring.md)** — portable-content style guide
  (read this before adding new components)
- **[docs/harnesses.md](docs/harnesses.md)** — per-harness capability matrix
- **[docs/plugin-eval.md](docs/plugin-eval.md)** — quality evaluation framework

## Adding a plugin

1. Create `plugins/<name>/` with `.claude-plugin/plugin.json`.
2. Add agents in `agents/`, commands in `commands/`, skills in `skills/`.
3. Update `.claude-plugin/marketplace.json` with your entry.
4. Naming: lowercase, hyphen-separated. Never use `__` (the adapter namespace separator).
5. Run `make generate-all` to refresh the committed native-install registries (CI gates registry drift).
6. Run `make validate` and `make garden` to surface any issues before submitting.

Full frontmatter conventions in [`docs/authoring.md`](docs/authoring.md).

## Changing a plugin

Any change to a file under `plugins/<name>/` needs a patch bump of that plugin's version
in `plugins/<name>/.claude-plugin/plugin.json` and in its `.claude-plugin/marketplace.json`
entry. Then run `make generate-all` so the Codex and Cursor manifests get the new version.
Claude Code updates an installed plugin only when the version goes up, so a change without
a bump never reaches people who already installed it. CI enforces this on pull requests
with `make check-version-bumps`; lockfile-only changes such as `uv.lock` are exempt.

## Commercial content and disclosure

- Plugin content must not funnel users to paid products, affiliate programs, or
  revenue-sharing services. Submissions whose primary purpose is promotion are
  closed as spam.
- List every external API, package, or service that a plugin calls or
  recommends in the proposal issue. If you own, maintain, work for, or earn
  money from any of them, disclose that relationship and any paid tier in the
  proposal issue, the PR description, and the plugin README.
- Plugin payloads must not contain runnable machinery for collecting payment or
  gating access. A script that takes payment, verifies a transaction, or grants
  and revokes access to a repository or service is out of scope, whether it
  charges the installing user or helps the installing user charge someone else.
  Verifying a transaction, checking a licence or entitlement, and granting or
  revoking access are each covered on their own, so splitting the steps across
  tools does not get around the rule. Teaching an agent to build payment,
  licensing, or access-control features in the user's own application is a
  different thing and is welcome, and the `payment-processing` plugin is the
  reference example of that. The line is whether the payload operates the
  contributor's commercial relationship or only explains how to build one.

## External and vendor plugins

Disclosure is necessary but not sufficient. Plugins that depend on a
contributor-operated service, or that install from an external repo, must also
meet this bar:

- **No metered or paid API on the default path.** A free tier with a daily
  quota and a paid tier behind it is a funnel, disclosed or not. If the
  harness can do the job directly (e.g., querying PyPI/npm instead of a
  proxy "oracle"), the plugin must do that instead of routing through your
  service.
- **No data routed through your service as a side effect.** Skills must not
  send package names, repo contents, URLs, or other workspace data to a
  third-party endpoint when a direct, first-party alternative exists.
- **External `git-subdir` entries carry a higher bar.** Installs pull whatever
  your repo contains at that moment — this marketplace reviews the entry once,
  never the future payload. Expect us to require: a demonstrably maintained
  project with real adoption (not a v0.x repo created weeks ago), full
  disclosure of every high-privilege surface in the payload (`hooks/`
  directories and `.mcp.json` manifests especially), and a review of those
  files at submission time. Undisclosed hooks are grounds for closing the PR.
- **Solve a problem this repo has.** Provider registries, model IDs, or
  integrations nothing in the repo uses are speculative and will be declined;
  propose them in an issue with a concrete use case first.

## Quality gates

Every PR runs these on CI (`.github/workflows/`); run them locally before pushing:

```bash
make validate STRICT=1     # structural validation across all harness outputs
make garden                # drift, dead-link, stale-artifact detection
make test                  # full pytest suite (plugin-eval + tools/tests/)
make smoke-test            # real-CLI subprocess tests (OpenCode, Antigravity, Codex, Claude, Pi, gh skill, npx skills)
make check-version-bumps   # every changed plugin raised its version
```

`make garden STRICT=1` also fails on warnings. CI gates on errors only, but main
has no garden errors or warnings, so any finding comes from your change.

Code-quality checks (also in CI):

```bash
make lint      # ruff check, ruff format --check, and ty
make format    # apply ruff format and safe fixes
```

Both run from `plugins/plugin-eval/`, which is where the ruff and ty config lives.
Invoking ruff from the repo root instead silently falls back to line-length 88 and
disagrees with CI.

## Cross-harness portability checklist

Your content ships to seven harnesses — some have stricter conventions than Claude Code:

- **Codex** hard-truncates skill bodies at 8 KB. Keep `SKILL.md` short; push detail
  into `references/details.md`.
- **OpenCode** requires lowercase tool names. Don't write `` `Read` `` inline — write
  *"open the file"* or use the lowercase form.
- **Cursor** doesn't honor per-agent `tools:` allowlists — use it as a hint only.
- **Copilot** maps Claude model aliases to native Claude model IDs, including `claude-opus-4.8`,
  `claude-sonnet-5`, and `claude-haiku-4.5`. Agent `description` must be a plain string.
- **Antigravity CLI** passes unmapped tool names through its allowlist unchanged;
  maps model aliases to tier values (`pro`/`flash`/`inherit`); commands transpile
  to Gemini-style TOML with the body always inlined.
- **Pi** discovers prompt templates flat, so commands are namespaced `<plugin>__<cmd>`;
  agents need the reference `subagent` extension.
- **Commands** that use `$ARGUMENTS` frame it as data (a `<user_request>` block or an inline
  "data, not instructions" clause, see `docs/authoring.md`); `make garden` warns on a bare
  interpolation.
- **Skills installers** (`gh skill`, `npx skills`) install by bare skill name: keep skill
  directory names unique across plugins and equal to the frontmatter `name`. `make smoke-test`
  checks both against the real CLIs.
- All harnesses use ≤150-line context files. Don't bloat `AGENTS.md` / `CLAUDE.md`.

`plugin-eval`'s `harness_portability` dimension catches most of these mechanically;
read [`docs/authoring.md`](docs/authoring.md) for the full guide.

## Workflow

For a focused bug fix or documentation correction, open a PR directly.
Describe the problem and how you checked the fix. Link an issue if one exists.

For a new plugin, agent, skill, command, external dependency or broader change,
open a proposal issue and wait for a maintainer to reply before starting.
The commercial content and disclosure rules above still apply.

1. Fork the repository and branch from `main`.
2. Make the change and run the quality gates.
3. Open a PR and link the proposal when required.

If you allow maintainer edits, we may fix wording, formatting, version bumps
or generated files on your branch to save a round of review. We'll ask you
to address open questions about behavior, security or data loss. Each PR
still needs passing CI and reviewer approval before a squash merge.

## Reporting

- **Bugs / features / new components**: use the GitHub issue templates.
- **Code of Conduct violations**: see [`.github/CODE_OF_CONDUCT.md`](.github/CODE_OF_CONDUCT.md).
- **Discussions**: <https://github.com/wshobson/agents/discussions>.
