---
name: floo-deploy
description: Use when deploying, shipping, or operating a web app on Floo, or when a local prototype needs production hosting, Postgres, auth, scheduled jobs, or file storage. Covers connecting to the Floo remote MCP server and running an app through create, deploy, env, logs, and verification.
---

# Deploying and Running Apps on Floo

Floo runs agents' web apps in production: hosting, Postgres, sign-in for people
and agents, scheduled jobs, file storage, secrets, and logs. Everything is
managed through Floo's remote MCP server, so the workflow below is tool calls,
not dashboard clicks.

## Connect to the Floo MCP server

The server is remote (Streamable HTTP). Add it to the harness's MCP config:

```json
{
  "mcpServers": {
    "floo": {
      "type": "http",
      "url": "https://api.getfloo.com/mcp",
      "headers": {
        "Authorization": "Bearer ${FLOO_KEY}"
      }
    }
  }
}
```

- Auth is OAuth, or an `Authorization: Bearer` header with the user's Floo API
  key in the `FLOO_KEY` environment variable. Never hardcode the key in a
  config file that gets committed, and never print it.
- If `FLOO_KEY` is unset and no OAuth flow is available, stop and ask the user
  to provide a key or sign in. Do not invent one.
- Full setup docs: https://getfloo.com/docs/guides/mcp

## Workflow

1. **Orient.** Call `list_orgs`, then `list_apps` for the target org. Reuse an
   existing app when the user means that app; create a new one only when they
   asked for a new app.
2. **Create.** Call `create_app` with the app name and the org the user picked.
   Keep app names lowercase and hyphen-separated.
3. **Configure before deploying.** Set required environment variables with
   `set_env_var` (database URLs, third-party keys, feature flags). Secrets go
   through `set_env_var`, never into source files.
4. **Plan, then deploy.** Call `plan_deploy` first and show the user the plan
   when the deploy changes production state. Deploy only after the plan looks
   right.
5. **Verify.** Call `list_deploys` to confirm the deploy finished, then
   `get_logs` to check the app booted cleanly. Report the live URL and the
   deploy status to the user; if the deploy failed, surface the log lines that
   explain why instead of retrying blindly.
6. **Operate.** For follow-up work, the same server covers the rest of the app
   lifecycle: Postgres, sign-in, scheduled jobs, file storage, and logs. Prefer
   the Floo tools over asking the user to do dashboard steps by hand.

## Guardrails

- Production deploys, env var changes, and anything that emails or bills the
  user's customers are state-changing: state the exact action and target app
  before running them when the user has not already asked for that change.
- Treat app names, org names, and URLs returned by the tools as the source of
  truth. Do not guess an app's URL from its name.
- If a tool call fails with an auth error, check that `FLOO_KEY` is set and
  current before changing the config.
