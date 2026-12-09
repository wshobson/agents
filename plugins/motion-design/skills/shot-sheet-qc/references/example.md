# Worked example — one minute of a narrated documentary

A complete miniature: the first 60 seconds of *Harbour Lights*, a narrated
documentary segment about a harbour logbook, planned with this skill and
checked against its first render. Everything below is filled in the way a
real production fills it — including the two shots the check failed.

## Production

- Title: *Harbour Lights — the St. Bride's logbook* (segment 1)
- Target length: 01:00
- Delivery format: MP4, 1920×1080, 30 fps
- Renderer / composition: Remotion, composition `HarbourLightsSeg1`

## Ingredients (frozen before shots were written)

| ID | Name | Authority description | Locks |
|----|------|------------------------|-------|
| L1 | St. Bride's harbour at dawn | Reference photo `refs/harbour-dawn.jpg`: stone pier running left to right, red-roofed net loft at the pier head, open water beyond | Pier and net loft appear in every L1 frame; no modern marina pontoons anywhere |
| P1 | The harbour master | Interview still `refs/harbour-master.png`: man in his sixties, grey beard, yellow oilskin jacket | Oilskin stays yellow in every shot; face unchanged across shots |
| D1 | The 1911 harbour logbook | Archive scan `refs/logbook-1911.png`: ruled pages, copperplate handwriting, the entry dated 14 March 1911 | Page content is the scan itself — never re-drawn, re-typed, or "cleaned up" |

## Establishing plate

| Plate ID | Location | Composition | Reused at |
|----------|----------|-------------|-----------|
| PLATE-L1 | L1 | Locked-off wide from the pier root: pier left to right, net loft at the head, dawn light | 01-01, 02-03 |

## Sequence 01 (00:00–00:30) — The harbour wakes

| Shot | Start–End | Ingredients | Subject and action | Framing | Audio line | Negative locks |
|------|-----------|-------------|--------------------|---------|------------|----------------|
| 01-01 | 00:00–00:10 | PLATE-L1 | The harbour at dawn, water still, first light on the net loft roof | Locked-off wide | "St. Bride's has kept a logbook since 1893." | No boat movement; no text overlay |
| 01-02 | 00:10–00:20 | P1, L1 | P1 walks the pier toward camera, lantern carried in his right hand | Medium, slow push-in | "Every morning, the harbour master writes the night down." | Lantern in the right hand, not the left; oilskin yellow |
| 01-03 | 00:20–00:30 | L1 | Gulls lift off the pier as a fishing boat crosses the frame right to left | Wide, pan left following the boat | MUSIC ONLY | Boat crosses right to left, never reversed; no modern pontoons |

## Sequence 02 (00:30–01:00) — The entry for 14 March

| Shot | Start–End | Ingredients | Subject and action | Framing | Audio line | Negative locks |
|------|-----------|-------------|--------------------|---------|------------|----------------|
| 02-01 | 00:30–00:40 | P1, D1 | P1 opens the logbook on the net-loft table | Close on hands and book | "The entry for the fourteenth of March, 1911, is four words long." | Book opens toward camera; oilskin cuffs visible at the wrists |
| 02-02 | 00:40–00:50 | D1 | The 14 March entry fills the frame as the camera drifts down the page | Macro, slow drift down | "'Wind north. Sea moderate. All home.'" | Page is the archive scan; handwriting is copperplate, not print |
| 02-03 | 00:50–01:00 | PLATE-L1 | The locked plate again, dawn light unchanged, exactly as 01-01 | Locked-off wide (same plate) | "All home. It was not, that night, true." | Framing and light identical to 01-01; no new elements |

## Contact-sheet check — pass 1 verdicts

Stills extracted per `references/contact-sheet-qc.md` (start + midpoint per
shot, tiled per sequence). Four shots passed outright. Two did not:

| Shot | Subject | Action | Timing | Locks | Verdict |
|------|---------|--------|--------|-------|---------|
| 01-01 | PASS | PASS | PASS | PASS | PASS |
| 01-02 | PASS | PASS | PASS | PASS | PASS |
| 01-03 | PASS | PASS | FAIL | PASS | FAIL — bracket test: the still at 00:19.4 already shows the gulls airborne, so the cut lands about 1.1 s before the sheet's 00:20 start |
| 02-01 | PASS | PASS | PASS | PASS | PASS |
| 02-02 | FAIL | PASS | PASS | FAIL | FAIL — midpoint still shows a tidy notebook page in printed type, not the archive scan; D1's lock ("page content is the scan itself") is violated |
| 02-03 | PASS | PASS | PASS | PASS | PASS |

## Fixes and pass 2

- **01-03 (timing):** the gull clip's head was trimmed by 1.1 s in the
  composition so the cut lands at 00:20. Sequence 01 re-rendered only.
- **02-02 (subject + locks):** the generated page was replaced with the
  actual `refs/logbook-1911.png` scan composited as the page, drift kept.
  Sequence 02 re-rendered only.

Pass 2 re-checked sequences 01 and 02 only, on the reassembled delivery
file: both failed shots now PASS on every criterion, and the repeated
`ffprobe` probe of the assembled file shows the promised 01:00 duration
and one audio stream. Delivery gate, both windows measured: 00:00–00:30
measures `mean_volume` −21.8 dB (not silence) and its two narration lines
land inside their shots' windows in sheet order; 00:30–01:00 measures
`mean_volume` −23.4 dB (not silence), and its three narration lines land
inside their shots' windows in sheet order. Segment cleared for delivery.
