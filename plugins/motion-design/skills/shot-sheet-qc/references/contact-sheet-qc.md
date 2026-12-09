# Contact-sheet check — full procedure

Run this on the exported delivery file, not on a preview or a timeline.
All commands use `ffmpeg` / `ffprobe`; the tiling step prefers ImageMagick
and gives an ffmpeg-only fallback. Times below use the example's shots;
substitute the real sheet's times.

## 1. Probe the render

Confirm the file is the length the sheet promises and carries the streams
the sheet requires:

```bash
ffprobe -v error -show_entries format=duration \
  -show_entries stream=codec_type,codec_name -of default=noprint_wrappers=1 render.mp4
```

Fail the check before looking at a single frame if the duration is more
than 1 second off the sheet's total, or if there is no audio stream while
any row's audio line is narration or SFX.

## 2. Extract the stills

For every shot, extract two stills: the first frame at the stated start,
and the midpoint frame. Seek after the input (`-ss` placed after `-i`) so
the seek is frame-accurate rather than keyframe-approximate:

```bash
mkdir -p qc/stills qc/brackets
# shot 02-02, sheet window 00:40–00:50: first frame at 40.0s, midpoint at 45.0s
ffmpeg -y -v error -i render.mp4 -ss 40.0 -frames:v 1 qc/stills/02-02_1_start.png
ffmpeg -y -v error -i render.mp4 -ss 45.0 -frames:v 1 qc/stills/02-02_2_mid.png
```

Every command carries `-y`: without it, ffmpeg asks before overwriting,
and a re-run of the extraction can exit 0 while leaving the previous pass's
stills in place, so the recheck silently scores old frames.

Name every still `<shot>_<position>_<start|mid>.png`, with position `1` for
the first frame and `2` for the midpoint, so filename sort order is time
order within the shot (`_mid` alone would sort before `_start`). For the
timing bracket test (Step 5 of the skill), also extract the frame at
start − 0.6 s for any shot whose cut looks early or late, and keep bracket
stills OUT of `qc/stills/` so they can never enter the contact-sheet glob:
`qc/brackets/02-02_pre.png`.

## 3. Tile the contact sheets

One sheet per sequence. With ImageMagick:

```bash
magick montage qc/stills/01-*.png -tile 4x -geometry 480x270+4+4 \
  -background gray20 qc/contact-sheet-seq01.png
```

Tiles fill row by row in filename order, so the sheet reads in shot order,
start still before midpoint still for each shot. Without ImageMagick, tile
with ffmpeg alone (`-y` here too, so a recheck replaces the old sheet):

```bash
ffmpeg -y -v error -pattern_type glob -i 'qc/stills/01-*.png' \
  -filter_complex 'scale=480:270,tile=4x2:margin=8:padding=4' \
  -frames:v 1 qc/contact-sheet-seq01.png
```

Set the tile grid to fit the sequence's still count (6 stills for a
3-shot sequence → `4x2` leaves two empty cells; that is expected).

## 4. Score every shot

Open the contact sheet beside the shot sheet. For each shot, check its two
stills against the row, in this order, and write the verdict down before
moving to the next shot:

1. **Subject** — the midpoint still shows the ingredient the row names,
   matching its authority description (the scanned page, the named
   building), not a plausible substitute.
2. **Action** — the midpoint still shows the row's action underway: a
   walking figure mid-stride, a book visibly opening. A held or static
   frame against an action verb fails.
3. **Timing** — locate the actual cut (the first frame of this shot) and
   compare its timestamp with the stated start: the shot passes only when
   the two are within 0.5 s. The `_1_start` still shows this shot, not the
   previous one; where the cut is disputed, the bracket still in
   `qc/brackets/` (start − 0.6 s) must still show the previous shot. The
   first shot of the video has no previous shot: its start is 00:00 by
   definition, so only its content is checked, never its timing.
4. **Locks** — read the row's negative locks one at a time and check each
   against both stills. One violated lock fails the shot outright.

Record verdicts in the shot sheet's verdict table: PASS, or FAIL with the
mismatch named in one clause ("printed page instead of the archive scan").
Do not write "minor" or "close enough" — the fix pass works from these
rows.

## 5. Audio spot-check (delivery gate)

Measure EVERY sequence's window, whatever its audio lines say — narration,
music only, or SFX. A music-only sequence whose music never made the render
is as much a delivery failure as missing narration:

```bash
ffmpeg -ss 30 -i render.mp4 -t 30 -af volumedetect -f null -
```

Do not add `-v error` to this one: `volumedetect` reports through the log,
and a quiet log level suppresses the very numbers the check needs. Read the
`mean_volume` line from the output. FFmpeg reports digital silence as a
`mean_volume` of `-91.0 dB` (its zero-power floor value), or `-inf` on some
builds: a window measuring `-inf`, or at or below −90 dB, counts as silent.
Record FAIL in the verdict table for every row of a sequence whose window
measures as silence. For sequences that carry narration lines, also listen
to the window once and confirm the sheet's lines land inside their shots'
windows, in order; the listening check applies only where narration exists.

## 6. Fix, reassemble, and re-check

Fix the cause named in each FAIL row (wrong asset, wrong trim, wrong prop)
and re-render only the affected sequences. Then assemble the corrected
delivery file from the replacement sequences and the untouched ones, and
run the recheck against that assembled file — never against the stale
pre-fix render, which no longer exists in the corrected cut. Repeat steps
2–5 for the affected sequences only, on the assembled file, and repeat the
step 1 probe (duration and streams) on it as well before clearing it.
Shots that passed are not re-scored. The video is ready when every row in
the verdict table reads PASS.
