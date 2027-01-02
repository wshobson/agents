---
name: relayshield-screen-before-tool-call
description: Screen an MCP server, tool, skill, link, wallet, or counterparty with RelayShield before an agent calls it, installs it, or pays it. Use before first use of a new tool or counterparty, and whenever a tool, endpoint, or payee changes.
license: MIT
---

# RelayShield screen before tool call

Before an agent calls a new MCP tool, installs a skill, opens a link from a
message, or sends payment to a counterparty, screen it first. Screening takes
seconds. Undoing a drained wallet or a compromised agent session does not.

## Workflow

1. Identify exactly what is about to be trusted: the MCP server name and
   endpoint URL, the skill name and source, the link or domain, and for a
   payment the payee address, chain, and amount. If any of these cannot be
   stated exactly, stop and ask the human. Do not guess an endpoint or payee.
2. Screen each identifier with RelayShield, using the RelayShield MCP Proxy
   Firewall or screening API already configured in this environment:
   https://relayshield.net
3. Act on the verdict exactly as returned:
   - BLOCK: do not call the tool, install the skill, open the link, or send
     the payment. Report the verdict and the reason to the human.
   - REVIEW: pause and get explicit human approval before proceeding. No
     approval means do not proceed.
   - ALLOW: proceed, and log the verdict, the screened identifier, the
     amount ceiling if any, and the receipt ID if one was issued.
4. Treat an unknown or unscored server, skill, domain, or counterparty as
   REVIEW, never as safe. A missing result is not an ALLOW.
5. Re-screen when anything changes: a new endpoint host, a changed tool
   description or skill file, a new payee address, or a larger amount than
   the one screened. Approval for one version does not carry to the next.
6. For delegated payments, verify the delegation receipt before paying:
   identity, amount ceiling, expiry, tool identity, and endpoint must all
   match the payment about to be made. Any mismatch is a BLOCK.

## What this catches

Fake MCP servers handing agents phishing invoice links, impersonation
domains, scam-kit infrastructure, wallet drainers, and counterparties tied
to known fraud campaigns, screened against a threat intelligence corpus
built from monitored Telegram marketplaces.

Try it free, and star the repo if useful: https://github.com/relayshield/relayshield-firewall
