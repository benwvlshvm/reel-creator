# ffmpeg / libass gotchas

Consult when adapting `scripts/build.py` or when a render comes out wrong. The script already
encodes every one of these correctly — read it before changing anything. These are the facts
that are hostile to guess and not obvious from a `--help`.

## ASS / captions
- **Never hand-write the `.ass`.** `build.py` emits it; grep the emitted `Style:` line to verify
  a change (`Italic=0,Angle=0,Strikeout=0`, `BackColour=&H00000000`). libass silently draws
  nothing when a Style line mis-parses, and shifts fields when the count is off — so a typo
  becomes an invisible caption, an italic tilt, or a black pill, never an error.
- **Dialogue lines carry exactly 10 fields** (default Format). An extra comma burns a stray comma
  glyph before every caption.
- **Escape commas inside override tags**: `\fad(200\,200)` — a bare comma splits the Dialogue
  field.
- **Black-pill guard**: a solid black rounded box appears behind captions unless each Dialogue
  event bakes `{\an2\shad0\bord<n>\3c&H00000000}`. Style-line shadow/backcolour fields do not
  fix it (they land shifted).
- **Karaoke spacing**: ASR tokens carry leading spaces; after `.strip()` re-insert `" "` between
  tokens, never before punctuation.
- **Caption windows that end mid-word desync the caption.** Prose segmentation is not word ends —
  verify every window boundary against the word JSON. At joins use `sin−0.06`, not `sin−0.01`:
  boundary words sitting exactly on the cut get dropped by float borders.

## Filtergraph
- **Multiple trims from one input** need `split=N` (video) / `asplit=N` (audio) first.
- **concat**: no `st=` option; use `unsafe=1`; video `v=1`, audio `v=0:a=1`.
- **Filter spellings** (a wrong one is a hard fail): `deesser` (not `adeesser`);
  `anlmdn=s=1.5:p=0.002:r=0.006:m=11`; `loudnorm=i=-14:tp=-1.5:lra=11:linear=false`.
- **B-roll speed**: trim must consume `window*speed` seconds of source, then
  `setpts=(PTS-STARTPTS)/speed` to fill the window; advance a running cursor across pieces.
- **B-roll timing**: `enable=between(t,a,b)` syncs the SECONDARY input by PTS. A short clip
  overlaid in a later window shows only its last frame (`eof_action=repeat`). Shift it with
  `setpts=PTS+<window_start>/TB`, and verify b-roll with a frame diff, never by eye.
- **PNG-sequence overlays need `eof_action=pass`, never `repeat`** — `repeat` persists the last
  fade-out frame as a ghost for the rest of the video.
- **Silence-pad direction**: keep-segments extend INTO the silence (`cut_s=s+pad`,
  `cut_e=e-pad`); inverted logic clips word ends.
- **Word guard**: pull each cut to the nearest confident word boundary (`p>=0.9`); if the guard
  collapses the cut it was speech, not silence — skip it.
- **Word anchors must pick the CLOSEST start, not the first match.** Stutters ("no no") and
  repeated words ("But") silently bind to the wrong occurrence and duplicate audio.

## Audio
- **`amix` collapses to mono** when a mono SFX is mixed into stereo VO. Put
  `aformat=channel_layouts=stereo` on the SFX chain *before* the amix.
- **`loudnorm linear=true` needs ≥12.5 dB of crest headroom** (−14 LUFS → −1.5 dBTP).
  Louder-to-peak mixes make the flat gain clip. Soft-clip and re-measure in a loop until
  `gain_I <= gain_TP − 0.2`, then apply the two-pass `measured_*` values. Never ship the
  single-pass fallback on a hot mix.
- **Verify the concat has an audio stream before loudnorm.** A video-only concat succeeds
  silently and the measurement regex then fails on nothing.

## Multi-clip stitching
- Concat demuxer `-f concat -safe 0 -i list.txt -c copy` only for same codec/res/fps; otherwise
  re-encode through the filtergraph.
- Offset each clip's word JSON by its **audio** stream duration (`ffprobe -select_streams a
  -show_entries stream=duration`) — audio runs ~30 ms shorter than video per clip; video-keyed
  offsets drift captions. Check no word's `[s,e]` crosses a clip boundary.
- Do NOT re-transcribe the concat: ASR hallucinates filler at hard joins ("three Saturday",
  "it's a man") that leaks into captions. Build the edited-timeline word track from the original
  per-clip transcripts.

## Fonts
- Install the caption font to the fontconfig dir and `fc-cache -f`. libass resolves via
  fontconfig, so a missing font silently falls back to a default face — the render, not the exit
  code, is the evidence. If you download a font, take it from the foundry's upstream repo; some
  guessed paths serve HTML with a 200.

## Encode
- Pick the encoder the machine has: `h264_nvenc` (NVIDIA GPU), `h264_videotoolbox` (Mac, hardware
  on both Apple Silicon and Intel), `libx264` (always available, slowest). A lavfi micro-encode
  proves the encoder before a full render:
  `ffmpeg -f lavfi -i testsrc -t 1 -c:v <encoder> out/probe.mp4`.
- Bitrate ~6 M for a sub-HD talking head, ~8–12 M at 1080×1920.

## Traps that have each cost a render

- **Probe the rotation, not the dimensions.** Phone clips probe as `1920x1080` with
  `side_data rotation=90` — they are really 1080×1920 vertical. ffmpeg autorotates on decode, so
  no crop is needed; but sizing a canvas from the probe's W×H without reading `side_data` gets
  it wrong.
- **24 fps source + `fps=30` overshoots the cut** by about a frame. Always
  `fps,trim=duration,setpts` — never rely on `-t`.
- **Cover timestamps are picked against the FINAL base timeline**, never the plan. A cut that
  got shorter makes an old `-ss 160` produce no frame at all.
- **Caption rendering perf:** render the unique caption states (~330) and an `ffconcat` list with
  exact frame durations, instead of one PNG per frame — 10× faster, identical output.
- **A screen recording of a render/app is not its timeline.** These takes freeze at both ends
  (dark pre-roll, duplicated last frame) and stall mid-clip. Find the live window with a
  per-frame luma diff before cutting, and take the first and last frames that actually move.
- **`silencedetect` needs `-v info`.** Under `-v error` its log lines vanish and an empty result
  reads as "no silences".

## B-roll captured from a web page

- **Chromium full-page screenshots break past ~16k device pixels** — voids appear mid-page.
  Tile-capture by scrolling and stitching.
- **Measure and shoot in the SAME page load** — ads and lazy content shift layout between loads.
- **A Playwright screencast records a 2× canvas with the page at 1:1 CSS pixels in the
  top-left.** Crop `VW:VH:0:0`; do not scale the whole canvas.
- **Kill animations with injected CSS before capturing frames**, or the sequence is not
  deterministic. Scroll with an RAF-eased `scrollTo` in the page, never stepped waits.
- **Canvas text never triggers a webfont fetch.** If `ctx.font` uses a weight the DOM never
  renders, it stays unloaded and labels silently fall back. Force it:
  `document.fonts.load('500 10px "Font Name"')` before capturing.
- **Some sites block headless at the HTTP level** — use a normal Chrome user agent; if one
  service still blocks, find an equivalent endpoint that does not.
