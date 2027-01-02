---
name: relayshield-screen-before-tool-call
description: Screen an MCP server, tool, skill, link, wallet, or counterparty with RelayShield before an agent calls it, installs it, or pays it.
license: MIT
metadata:
  requires:
    mcps: [relayshield]
---
# RelayShield screen before tool call
Setup: add RelayShield MCP server https://mcp.relayshield.net/mcp or set RELAYSHIELD_API_KEY. If RelayShield is unreachable or errors, BLOCK the action, fail closed.
Workflow:
1. Identify MCP server name and endpoint, skill name and source, link or domain, payee address, chain, amount. If exact values cannot be stated, stop and ask human.
2. Screen with RelayShield counterparty-screen: POST https://api.relayshield.net/v1/counterparty-screen with JSON {"address":"0x...","chain_id":8453,"amount_usdc":10,"source":"agent"} and header x-api-key: $RELAYSHIELD_API_KEY. Response verdict BLOCK, REVIEW, or ALLOW with reason and receipt_id.
3. BLOCK stops. REVIEW requires human approval. ALLOW proceeds and logs receipt_id, verdict, amount ceiling, expiry, tool identity, endpoint.
4. Unknown, unscored, unreachable, or erroring screening BLOCKS. Never proceed on no result.
Try it free, and star the repo if useful: https://github.com/relayshield/relayshield-firewall
