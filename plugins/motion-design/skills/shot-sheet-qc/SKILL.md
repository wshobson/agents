---
name: shot-sheet-qc
description: Use when producing a rendered video that has to match a plan — a narrated documentary, explainer, or demo built in Remotion or any MP4 pipeline. Lock the ingredients, write a timed shot sheet, then verify the finished render against the sheet with a contact-sheet check before delivery.
---

# Shot sheet planning and render QC

A render is not done when it exports. It is done when the exported file passes a
check of sampled frames against the shot sheet it was planned on. This skill runs
both halves: plan on paper first, then check the file, never the preview.

## Step 1: Lock the ingredients

Before any shot is written, list every place, person, and document the video
will show, one row each:

- **ID** — `L1`, `L2` for locations, `P1` for people, `D1` for documents and
  key objects.
- **Name** — the subject as the narration names it.
- **Authority description** — the reference the frame must match (a photo, an
  archive scan, a spec), and where that reference lives.
- **Locks** — the attributes that must not change anywhere in the video:
  colours, handedness, page content, skyline, wardrobe.

Freeze the list before Step 3. No shot may reference an ingredient that is not
in the list. Adding an ingredient later means re-checking every shot that
shows its location or person.

## Step 2: Lock one establishing plate per location

For each location, fix one wide establishing frame — composition, framing,
time of day — and give it an ID (`PLATE-L1`). Every return to that location
reuses the same plate. A location that looks different each time it appears
fails the check in Step 5 even if each frame is attractive on its own.

## Step 3: Write the shot sheet

Group shots into sequences of about 30 seconds. One row per shot, with exactly
these fields:

- **Shot** — `<sequence>-<shot>`, e.g. `02-03`.
- **Start–End** — `mm:ss` within the video.
- **Ingredients** — IDs from Step 1 (a plate counts as its location).
- **Subject and action** — one subject, one action. "P1 opens the logbook,"
  not "P1 is at the harbour doing things."
- **Framing** — shot size and camera behaviour: locked-off, push-in, pan.
- **Audio line** — the exact narration sentence in quotes, or `MUSIC ONLY`,
  or `SFX: <what is heard>`.
- **Negative locks** — what must not appear or change in this shot, drawn from
  the ingredient locks: "lantern in the right hand, not the left"; "page is
  the archive scan, never re-typed."

The blank template is in `references/shot-sheet-template.md`; a filled
two-sequence sheet with its check results is in `references/example.md`.

## Step 4: Render pass 1

Render the whole video to its delivery format (MP4). Do not fix shots
mid-render based on previews: the check in Step 5 runs on the exported file,
because the file is what ships.

## Step 5: Run the contact-sheet check

Extract one still at the midpoint of every shot, plus one at each shot's
first frame, and tile them into one contact sheet per sequence. For shots
whose action unfolds over time (walks, opens, crosses), also extract one
still per second between the first frame and the midpoint and scan them in
order: the check's guarantee covers every sampled frame, and any sampled
frame that breaks a lock fails the shot. The exact extraction and tiling
commands, and the verdict table format, are in
`references/contact-sheet-qc.md`. Score every shot on four criteria:

- **Subject** — the frame shows the ingredient named in the row, matching its
  authority description. A generic substitute (a notebook instead of the
  scanned logbook) fails.
- **Action** — at the midpoint still, the row's action is visibly underway.
  A static frame where the sheet says "walks" or "opens" fails.
- **Timing** — locate the actual cut (this shot's first frame) and compare
  its timestamp with the stated start: the shot passes only when the two
  are within 0.5 s. Bracket the stated start to find the cut: the still at
  start − 0.6 s must show the previous shot, and the still at the stated
  start must show this shot. The first shot of the video has no previous
  shot; its start is 00:00 by definition and only its content is checked.
- **Locks** — every negative lock in the row holds. Any violated lock fails
  the shot even when the other three criteria pass.

Record one verdict per shot — PASS, or FAIL with the mismatch named
("02-02: page is printed text, not the archive scan"). A sequence passes only
when every shot in it passes.

## Step 6: Fix, re-render, reassemble, re-check

Fix only what failed and re-render only the affected sequences. Then
assemble the corrected delivery file from the replacement sequences and
the untouched ones, and re-run Step 5 on the affected sequences against
that assembled file — never against the stale pre-fix render. Repeat the
file-level probe (duration and streams) on the assembled file before
clearing it. Never re-check from memory and never waive a FAIL because the
shot "looks good" — a failed lock is a wrong fact on screen.

## Delivery gate

Two audio checks, kept deliberately brief (this skill plans and checks
pictures; it is not an audio-engineering workflow):

- Probe the file and confirm an audio stream exists whenever any row's audio
  line is narration or SFX.
- Measure every sequence's window, whatever its audio lines say. FFmpeg
  reports digital silence as a `mean_volume` of −91.0 dB (or `-inf`): a
  window at or below −90 dB counts as silent, and every row of that
  sequence fails, even if every frame passed. For sequences that carry
  narration, also confirm the sheet's lines are audible inside their
  shots' windows, in sheet order.

## Tools

- A renderer that exports MP4 — the workflow is written around Remotion
  compositions, but the check half works on any exported MP4.
- `ffmpeg` and `ffprobe` — still extraction, tiling fallback, stream and
  duration probes.
- ImageMagick (`magick montage`) — contact-sheet tiling.

No paid requirements: every tool above is free and open source, except that
Remotion itself is free for individuals and small teams and needs its own
company licence at larger sizes (see the plugin README). The author of this
skill has no commercial ties to any of these tools.
