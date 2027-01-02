# Motion design

Plan a video on a locked shot sheet, then verify the finished render against
that sheet before it ships. The plugin's single skill, `shot-sheet-qc`, covers
both halves of the workflow: ingredients-first shot planning (locked
ingredient list, one locked establishing plate per location, timed shot
sheets in ~30-second sequences) and a contact-sheet check that compares the
exported file frame by frame against the sheet — subject, action, timing,
and negative locks — before delivery.

## Prerequisites

The skill is guidance plus small shell commands. It supplies no executables;
install the tools locally:

- **A renderer that exports MP4.** The workflow is written around
  [Remotion](https://www.remotion.dev/) compositions, but any renderer works
  for the check half — it operates on the exported file.
- **FFmpeg and FFprobe** — still extraction, stream and duration probes, and
  the tiling fallback. Free and open source (LGPL/GPL).
- **ImageMagick 7** (`magick montage`) — contact-sheet tiling. Free and open
  source. Optional: the skill documents an ffmpeg-only tiling fallback.

## Paid requirements and ties

None. The skill charges nothing, gates nothing, and sends no data anywhere.
FFmpeg, FFprobe, and ImageMagick are free and open source. Remotion is free
for individuals and companies of up to three people; larger companies need
Remotion's own company licence — that is Remotion's licensing, and this
plugin's author has no commercial relationship with Remotion, the FFmpeg
project, or ImageMagick: no employment, no affiliate arrangement, no revenue
share. If Remotion's licence does not fit, use any other MP4 renderer; the
planning and checking workflow is unchanged.

## Use and limits

Give the agent a video to plan or a render to check. For planning, it will
ask for (or draft) the ingredient references first — a shot sheet is only as
good as the authority descriptions it locks. For checking, it needs the
exported MP4 and the shot sheet it was planned on; without the sheet there
is nothing to check against, and the skill will say so rather than grade
from impressions.

The check verifies that the render matches the plan. It does not judge
whether the plan was good, and it is not an audio-engineering workflow: the
only audio checks are that narration exists and lands in the right windows.
Loudness, mixing, and caption timing belong to dedicated audio tooling.
