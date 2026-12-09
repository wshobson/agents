# Floo

Deploy and run production web apps on Floo through its remote MCP server:
hosting, Postgres, sign-in for people and agents, scheduled jobs, file storage,
secrets, and logs, all managed by the agent through MCP tool calls.

The plugin ships one skill, `floo-deploy`, which walks the agent through
connecting to the Floo MCP server (`https://api.getfloo.com/mcp`, Streamable
HTTP, OAuth or a `FLOO_KEY` bearer token) and running an app end to end:
`list_orgs`, `list_apps`, `create_app`, `plan_deploy`, deploys, `set_env_var`,
and `get_logs`. Setup docs: https://getfloo.com/docs/guides/mcp

## Disclosure

Required by this repo's CONTRIBUTING.md for external and vendor plugins:

- This plugin is submitted by the Floo team. Floo is the only external service
  the plugin calls or recommends.
- Floo is a commercial, usage-based paid service. There is no free tier. The
  skill's only job is operating apps the user has chosen to run on Floo; it
  does not collect payment, verify licences, or gate access to anything.
- The plugin contains no hooks and no scripts. The only privileged surface is
  the MCP server configuration snippet in the skill, which points the user's
  own harness at Floo's remote MCP endpoint with the user's own API key.
- No workspace data is sent anywhere except to Floo's MCP endpoint, and only
  when the user invokes Floo tools through it.
