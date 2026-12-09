# reel-creator

A generic backbone workflow for an AI agent to turn raw talking-head clips into a finished
vertical reel (cut, captions, mix, QC, delivery bundle) with a fully local ffmpeg pipeline —
including hand-off to an Instagram Edits MCP when connected.

**The workflow lives in [`SKILL.md`](SKILL.md).** `scripts/` is the tested reference
implementation — tune the cfg, don't rewrite the scripts. `references/ffmpeg-gotchas.md` is
the trap list.

## Install (as an agent skill)

Clone or copy this folder into your agent's skills directory, e.g.

    git clone https://github.com/benwvlshvm/reel-creator.git ~/.agents/skills/reel-creator

## One-time machine bootstrap

- ffmpeg with libass (`brew install ffmpeg` on macOS; verify `ffmpeg -hide_banner -filters | grep subtitles`)
- a Python venv: `pip install faster-whisper numpy pillow`
- a caption font (e.g. Poppins SemiBold) in the fontconfig dir + `fc-cache -f`

Encoder selection (nvenc / videotoolbox / libx264) is automatic in `scripts/build.py`.
