---
name: reel-creator
description: "Backbone workflow for turning raw talking-head clips into a finished vertical reel with a local ffmpeg pipeline: ingest, probe, style-lock, transcribe, cut, caption, mix, QC gate, delivery bundle — and hand-off to an Instagram Edits MCP when one is connected. Use when asked to edit raw footage into a Reel/TikTok/Short, or to prep a finished reel for Instagram Edits."
---

# Reel Creator — backbone workflow

Raw talking-head clips in, one finished vertical reel out. Everything runs locally: ffmpeg for
cut/caption/grade/encode, a local ASR for word-timed transcripts. No cloud editor, no paid tool.

Two decisions cost the most re-renders, so they lead every run:

- **Raw is the spec.** Render at the source's exact resolution and pixel aspect. Never upscale
  (it invents pixels and reads as "lost the phone quality"), never force 9:16 (a non-uniform
  stretch deforms faces). Only cut, stitch, caption, mix.
- **Match the sample.** The creator's own posted clips are the style authority. Measure them
  before building; never invent a look. An export from the creator's Meta **Edits** app is the
  gold-standard sample — it is exactly the look their audience already sees.

`scripts/` is the proven reference implementation — **copy and tune the cfg, don't rewrite the
script.** The prose here states *what* to decide; the scripts are the single source of truth for
*how* the ffmpeg filtergraph and the `.ass` captions are built. Deep syntax and the full trap
list: [`references/ffmpeg-gotchas.md`](references/ffmpeg-gotchas.md).

## Working folder

One folder per reel, three subfolders:

    <reel>/
      raw/    source clips — never edited in place
      work/   transcripts, silence maps, the cfg, STYLE.md
      out/    render, .ass, covers, QC report

A render intermediate is disposable; the durable artefacts are the cfg, the final mp4 and
`STYLE.md`.

## Pipeline

Work the steps in order; each ends on its *Done* criterion.

1. **Intake** — clips plus a one-line brief: goal, target length, anything to avoid. Copy clips
   into `raw/`; `ffprobe` each for width/height/fps/duration **and the rotation `side_data`**
   (phone clips probe as landscape with `rotation=90` — they are really vertical). Record an md5
   per clip so a re-sent clip dedupes instead of re-transcribing.
   *Done: every clip probed, dims/fps/durations/rotation on record.*
2. **Style-lock** — for a new creator or a new content type, get 1–2 clips of their real posts
   and measure them (ffprobe + look at frames): caption font/colour/placement/behaviour, cut
   cadence, punch-in amount, whether there is a headline card, audio feel. Write `work/STYLE.md`
   with what you measured. Skip only when `STYLE.md` already exists — then re-read it before
   building. If no sample exists and none can be had, build to the *Style defaults* below and say
   so explicitly.
   *Done: a concrete style reference exists on file, not a guess.*
3. **Transcribe** — `python scripts/transcribe.py <clip> work/<clip>_words.json` per clip: local
   faster-whisper, `word_timestamps=True`. Never re-transcribe a stitched concat — ASR
   hallucinates filler at hard joins and it leaks into captions.
   *Done: a word-timed JSON per source clip covering all spoken content.*
4. **Cut plan** — two tightening passes, both on the word-timed JSON:
   (a) *silence map*: `ffmpeg -af silencedetect=noise=-30dB:duration=0.4` (run at `-v info`;
   `-v error` hides its own log lines and an empty result masquerades as "no silences") → keep-
   segments that extend **into** the silence (`cut_s = s + pad`, `cut_e = e − pad`), with a word
   guard that pulls every cut to the edge of the nearest confident word (`p ≥ 0.9`); if the guard
   collapses the cut it was speech, not silence — skip it.
   (b) *creative cut*: content-level edits — rants and divergence removed at sentence
   boundaries, segments joined clean. Build the edited word track from the ORIGINAL per-clip
   transcripts offset by each segment's measured **audio** stream duration (`ffprobe
   -select_streams a`), clamped to neighbouring word edges.
   Structure is hook-first: the first sentence is a bold claim or news beat; then story/value
   with specifics and proof; then a casual spoken CTA. Target 20–90 s unless briefed otherwise.
   *Done: the cfg's `silences`, `trim_in/out`, `min_gap`, `pad` and EDL are populated against the
   transcripts.*
5. **Build the cfg** — copy `scripts/cfg.example.json` to `work/<reel>.json`. Set head/words/out,
   `head_wh` from the probe, the cut keys, `zooms` (punch-ins `[[src_start, zoom, cx, cy], …]`,
   1.05–1.10), optional b-roll keys, and the style keys from `STYLE.md`. Leave `canvas_w/h` unset
   so it renders at source res. If the source came from a screen recording, find the live window
   with a per-frame luma diff first — the ends freeze.
   *Done: cfg complete; canvas = source dims; style keys trace to `STYLE.md`.*
6. **Render** — `python scripts/build.py work/<reel>.json` → mp4 + `.ass` beside it.
   *Done: mp4 exists at source resolution.*
7. **QC gate — both halves or don't ship:**
   (a) mechanical: `python scripts/qc.py out/<reel>.mp4 --w <W> --h <H>` → **ALL PASS**
   (codec, A/V sync `frame_count / fps == audio_duration`, faststart, −14 LUFS, audio format,
   duration).
   (b) visual: extract a contact sheet and look at it — captions upright, low, clear of the
   face; no black pill behind captions; no headline card where STYLE.md says none; faces
   undistorted; b-roll clean. Pixel-probing cannot separate pill-black from dark-footage-black;
   your own eyes on frames are the arbiter.
   If a check fails, fix the pipeline and re-render — a reel that skipped QC never ships.
   *Done: ALL PASS printed and every frame on the sheet actually looked at.*
8. **Delivery bundle** — one pass, one message: the final mp4, cover options, 3 one-line caption
   options, the QC report. Covers come from the caption-free base (or the raw — never a burned-
   caption frame): pick the sharpest hand-on-subject frame, and either a near-black rounded pill
   low on frame (`scripts/cover_pill.py`) or a bold all-caps title above the head, whichever
   STYLE.md locked. The **no-spoiler rule** governs cover pill, title and description alike: each
   poses the tension or decision and hides the payoff — the reveal stays inside the video.
   *Done: mp4 + covers + 3 descriptions + QC report handed over.*
9. **Hand-off / Edits** — if an Instagram Edits MCP is connected, hand it the finished bundle:
   the pipeline owns cut, captions and loudness; Edits owns music, stickers, hashtags and
   publishing. Read the MCP's tool list at run time and map the bundle onto it — never assume
   tool names. With no MCP connected, deliver the files and note what remains (post in-app:
   pick the in-app music bed at post time — licensing-safe; hashtags and post time are the
   creator's call; offer 3 options, don't pick).
   *Done: the bundle reached its destination and the remaining creator steps are named.*
10. **Log** — append a dated session entry (what was built, what shipped) and any durable lesson
    (a new trap, a style correction the creator made) to the workspace's log and to `STYLE.md`.
    The first two or three reels are calibration: say what you would change and fold the answer
    into `STYLE.md`.
    *Done: the lesson from this reel is on disk.*

## Frame — raw is the spec

Render at the source's exact W×H. `build.py` sizes captions as fractions of canvas height, so one
cfg scales to any source res; only set `canvas_w/h` when the brief genuinely asks for a new
frame, and then preserve the pixel aspect (crop a centre region at the source's aspect, never a
non-uniform scale). If the creator ever says "squished", the fix is the source capture, never a
stretch filter.

## Style defaults — start here, then let the sample overrule

Measured from well-performing talking-head feeds; keep what the sample confirms, replace what it
contradicts.

- **Captions**: word-by-word karaoke — spoken words white, upcoming dim grey; a clean geometric
  sans (Poppins SemiBold); size ≈ 2.5 % of frame height; centred ≈ 76–80 % down; thin black
  outline; phrases of 3–6 words.
- **Cut cadence** 1–3 s; punch-ins 1.05–1.10 on long monologue beats; no dead air at 0:00 —
  trim to the first word.
- **Grade**: a light touch only — `eq=brightness=0.02:contrast=1.07:saturation=1.06:gamma=1.12`
  plus a mild unsharp rescues dark footage; colour stays natural.
- **Audio**: highpass → denoise → de-ess → compress → `loudnorm` −14 LUFS / −1.5 dBTP.
- **Callout tags** (optional, sample-dependent): white rounded box, dark text, stacked from upper
  third, fading in at the spoken moment and persisting — each a compression of a line actually
  spoken.
- **B-roll**: ask for the assets (screen recordings, close-ups, screenshots); never fake it.
  Caption continues over the cutaway.

**The never list** (each entry exists because it cost a correction): heavy grading or LUTs on
faces; meme SFX, emoji stickers, transition swooshes; jump-cutting every word; adding overlays
the brief didn't ask for; text overlay at the video's open unless the sample shows it (covers may
carry text); changing the creator's words when tightening — cut pauses, not meaning; cropping
out hands, mic or gestures when reframing; scrubbing personality out while tightening.

## Environment bootstrap (any machine, once)

- **ffmpeg must be a libass build** — verify `ffmpeg -hide_banner -filters | grep subtitles`
  before the first caption render; an ffmpeg without libass produces a captionless reel that
  still passes every mechanical check except the visual half. On macOS: `brew install ffmpeg`
  ships libass. Fonts go in the fontconfig dir (`~/.fonts` or `/Library/Fonts`) + `fc-cache -f`;
  a missing caption font silently falls back to a default face — check the render, not the exit
  code.
- **Encoder**: `build.py` auto-picks from what the machine's ffmpeg offers — `h264_nvenc`
  (NVIDIA), `h264_videotoolbox` (any Mac), else `libx264`. A lavfi micro-encode
  (`ffmpeg -f lavfi -i testsrc -t 1 -c:v <encoder> out/test.mp4`) proves the encoder before the
  first full render.
- **Python**: a venv with `faster-whisper`, `numpy`, `pillow` covers `scripts/` (`pip install
  faster-whisper numpy pillow`). CPU transcription is fast enough; there is no GPU requirement.
