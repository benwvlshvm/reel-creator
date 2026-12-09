#!/usr/bin/env python3
"""Transcribe a video's audio with faster-whisper, word-timed.

Usage: python transcribe.py <video> [out.json] [language]

Omit language for auto-detect ("en" pins it). Output JSON:
  {video, duration, segments: [{start, end, text, words: [{start, end, word, p}]}]}
build.py reads this nested shape directly (or a flat [{w,s,e,p}] list).

PyAV quirk workaround kept from the original: decode audio to numpy via an ffmpeg
subprocess instead of handing file paths to faster-whisper.
"""
import json
import subprocess
import sys

import numpy as np
from faster_whisper import WhisperModel


def load_audio(path: str, sr: int = 16000) -> np.ndarray:
    cmd = [
        "ffmpeg", "-v", "error", "-i", path,
        "-map", "a:0?", "-ac", "1", "-ar", str(sr),
        "-f", "f32le", "-",
    ]
    raw = subprocess.run(cmd, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def main() -> None:
    video = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else video.rsplit(".", 1)[0] + ".transcript.json"
    language = sys.argv[3] if len(sys.argv) > 3 else None

    audio = load_audio(video)
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, info = model.transcribe(
        audio, language=language, word_timestamps=True, vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 400},
    )
    result = {
        "video": video,
        "duration": info.duration,
        "segments": [
            {
                "start": round(s.start, 3),
                "end": round(s.end, 3),
                "text": s.text.strip(),
                "words": [
                    {"start": round(w.start, 3), "end": round(w.end, 3),
                     "word": w.word.strip(), "p": round(w.probability, 3)}
                    for w in s.words
                ],
            }
            for s in segments
        ],
    }
    with open(out, "w") as f:
        json.dump(result, f, indent=1)

    for s in result["segments"]:
        print(f"[{s['start']:7.2f} - {s['end']:7.2f}] {s['text']}")


if __name__ == "__main__":
    main()
