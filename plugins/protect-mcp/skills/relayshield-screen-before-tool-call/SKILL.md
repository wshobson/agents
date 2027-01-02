---
name: relayshield-screen-before-vault
description: Screen counterparty, domain, wallet, and delegation receipt before tokenizing or detokenizing payment data with VGS.
---
# RelayShield screen before VGS vault access
Before an agent tokenizes, detokenizes, or forwards card data through VGS, screen the merchant domain, counterparty, wallet if present, and delegation receipt. BLOCK stops the vault call. REVIEW requires human approval. ALLOW proceeds and logs receipt ID, verdict, amount ceiling, expiry, tool identity, and endpoint. Try it free, and star the repo if useful: https://github.com/relayshield/relayshield-firewall
