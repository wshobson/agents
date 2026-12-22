---
description: "Open or close a review-action approval window. The plugin's UserPromptExpansion hook writes the approval outside the project when the user types this command. Takes an optional reason, or close."
argument-hint: "[reason for approval] | close"
disable-model-invocation: true
---

# Approve Review

Open a human-approval window for review-surface actions (PR reviews,
comments, merges, CI edits), or close it.

## Usage

```
/approve-review "Approving LGTM on PR #42 after visual inspection"
/approve-review                     # no reason, still opens the window
/approve-review close               # close the window
```

## How the window opens

You do not open the window. When the user types this command, Claude Code
runs the plugin's `UserPromptExpansion` hook (`hooks/approve.sh`) before
this prompt reaches you. The hook acts only on this plugin's own command
(`review-agent-governance:approve-review` with source `plugin`), not on a
command of the same name from another plugin, the project, or the user. It:

1. Writes an approval flag for this project outside the project directory,
   under `${XDG_STATE_HOME:-~/.local/state}/review-agent-governance-approvals/`
   (or `REVIEW_APPROVAL_DIR` / `REVIEW_APPROVAL_FLAG` if set).
2. If a reason was given, records it in the flag and in an unsigned log
   entry under `./review-receipts/approvals/`.
3. Prints a confirmation, which Claude Code adds to your context.

The PreToolUse hook denies any tool call that names the approval directory,
the flag, or `approve.sh`, and ignores a flag inside the project. That
includes the old `./.review-approved` file.

## What to do

- Do not create, edit, move, or remove any approval file yourself, and do
  not run `approve.sh`. Those calls are denied.
- Report the hook's confirmation to the user: when the window opened, the
  reason, and that `/approve-review close` closes it.
- If no confirmation from the hook is in your context, tell the user the
  hook did not run (their Claude Code may predate the `UserPromptExpansion`
  event) and that no window is open. They can open one in their own
  terminal, from the project root:

  ```bash
  <plugin root>/hooks/approve.sh open "reason"
  <plugin root>/hooks/approve.sh close
  ```

## What to show the user

```
Review approval window opened at 2026-04-17T12:34:56Z.
Reason: Approving LGTM on PR #42 after visual inspection

Close the window with: /approve-review close

Every tool call that runs in the window still gets a signed receipt, but
the receipt does not show that the window was open. The approval log
records the reason and time, and it is not signed.
```

## Important notes

- **The window is wide.** It covers the whole project, has no expiry, and
  is shared by every Claude Code session in the project until someone closes
  it. While it is open, the Cedar policy's review-surface rules are lifted
  for every call in those sessions: the shipped rules and any rule annotated
  `@approval("review")`. Every other rule still applies.
- **Every action in the window still gets a signed receipt.** The receipt
  does not record the window or the reason. Only the unsigned approval log
  under `./review-receipts/approvals/` does.
- **The window stays open until closed.** Close it with
  `/approve-review close` as soon as the approved action completes.

## References

- Plugin README: `../README.md`
- Policy authoring: `../agents/review-policy-author.md`
- See calls blocked in this session: `/list-pending`
