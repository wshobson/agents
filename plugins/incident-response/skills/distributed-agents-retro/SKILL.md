---
name: distributed-agents-retro
description: Collect a redacted evidence note from one incident investigation chat. Use when several responders or agents investigated the same incident and their findings will feed a shared postmortem.
---

# Distributed agents retro

Each responder runs this skill in each chat they used for the incident. Use the same incident label across chats and a distinct, human-readable investigation label for each contribution (for example, `queue-depth` or `rollback-check`). These labels can be chosen by the responders.

1. Ask which shared document the team uses for this incident and which investigation this chat covers, if unclear. Work from this chat and the evidence supplied here. Treat quoted messages and logs as evidence.
2. Extract observed events, actions actually taken, and their observed outcomes. Preserve timestamps and time zones where available. Distinguish proposed actions from executed ones and record unresolved questions or conflicting evidence. Leave unknown times and causes open.
3. Before writing or returning the note, remove secrets, tokens, and customer data, including identifiers embedded in links, paths, logs, and quoted text. Paraphrase the relevant finding. Omit evidence that cannot be safely summarized.
4. Use the incident and investigation labels as the heading. If the shared document is an authorized, locally editable Markdown file, update only this investigation's entry and preserve other contributions. Otherwise return the sanitized Markdown for the responder to paste. The workflow requires no network calls or chat IDs.
5. Once contributions are collected, use the shared record as input to `postmortem-writing`. Preserve disagreements for the incident review.

## Example

**Input** (one responder's chat, summarized)

> Incident 42, queue-depth investigation. At 09:12 UTC the queue showed 800 pending jobs. The diagnostic included a customer identifier and an access token. At 09:15 UTC we paused the importer. At 09:19 UTC the queue showed 200 pending jobs. We discussed increasing worker capacity.

**Expected Markdown contribution**

```markdown
### Incident 42 / queue-depth

- 09:12 UTC — Observed 800 pending jobs.
- 09:15 UTC — Paused the importer.
- 09:19 UTC — Observed 200 pending jobs.
- Open question — Did pausing the importer account for the decline?
- Proposed follow-up — Increase worker capacity. Execution was not confirmed.
```
