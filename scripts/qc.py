#!/usr/bin/env python3
"""Pre-delivery QC gate for exported reels. Run on any final mp4.

Usage: python qc.py out/<reel>.mp4 [--w W --h H --fps F] [cover.jpg]
Exit code 0 = all pass. Prints PASS/FAIL per check.

--w/--h are the expected frame; pass the SOURCE dims (raw is the spec — a render that
changed resolution has drifted from the plan). Omit them and the resolution check reports
the actuals instead of failing.

Checks:
  1. Video codec h264 + resolution + fps
  2. A/V sync: video frame count vs audio duration
  3. faststart: moov box before mdat
  4. Loudness -14 LUFS +/-1.5
  5. Stereo 48k AAC audio
  6. Duration in range
  7. Cover file exists + valid image + same dimensions (if given)
"""
import json
import struct
import subprocess
import sys


def probe(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path],
        capture_output=True, text=True)
    return json.loads(r.stdout)


def frame_count(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", path],
        capture_output=True, text=True)
    return int(r.stdout.strip())


def loudness(path):
    r = subprocess.run(["ffmpeg", "-i", path, "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    lines = r.stderr.splitlines()
    try:
        summary = next(i for i, l in enumerate(lines) if "Summary:" in l)
    except StopIteration:
        return None
    for line in lines[summary:summary + 10]:
        if "I:" in line and "LUFS" in line:
            return float(line.split("I:")[1].split("LUFS")[0].strip())
    return None


def moov_first(path):
    """True if top-level moov box appears before mdat."""
    with open(path, "rb") as f:
        pos = 0
        while pos < 64 * 1024 * 1024:  # scan max 64MB of box headers
            f.seek(pos)
            header = f.read(8)
            if len(header) < 8:
                return None
            size, typ = struct.unpack(">I4s", header)
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0]
                typ = header[4:8]
            typ = typ.decode("latin1")
            if typ in ("moov", "mdat"):
                return typ == "moov"
            if size <= 0:
                return None
            pos += size
    return None


def main():
    args = [a for a in sys.argv[1:]]

    def pop_flag(name):
        if name in args:
            i = args.index(name)
            val = args[i + 1]
            del args[i:i + 2]
            return val
        return None

    _w, _h, _f = pop_flag("--w"), pop_flag("--h"), pop_flag("--fps")
    W = int(_w) if _w else None
    H = int(_h) if _h else None
    fps_exp = float(_f) if _f else 30.0
    video = args[0]
    cover = args[1] if len(args) > 1 else None
    results = []

    def check(name, ok, detail=""):
        results.append((name, ok, detail))

    fmt = probe(video)
    if "streams" not in fmt:
        print(f"[FAIL] unreadable video file: {video}")
        print("\n1 CHECK(S) FAILED")
        sys.exit(1)
    v = next((s for s in fmt["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in fmt["streams"] if s["codec_type"] == "audio"), None)
    if v is None or a is None:
        print(f"[FAIL] missing {'video' if v is None else 'audio'} stream in {video}")
        print("\n1 CHECK(S) FAILED")
        sys.exit(1)

    check("video codec h264", v["codec_name"] == "h264", v["codec_name"])
    actual = f'{v["width"]}x{v["height"]}'
    if W and H:
        check(f"resolution {W}x{H}", v["width"] == W and v["height"] == H, actual)
    else:
        check("resolution recorded (pass --w/--h to enforce)", True, actual)
    fps = eval(v["r_frame_rate"]) if "/" in v["r_frame_rate"] else float(v["r_frame_rate"])
    check(f"fps {fps_exp:g}", abs(fps - fps_exp) < 0.01, f"{fps}")

    fc = frame_count(video)
    adur = float(a["duration"])
    drift = abs(fc / fps - adur)
    # tolerance = 4 frames: per-segment AAC framing + fps rounding sit at ~3 frames even on a
    # correct build (measured); the drift bug this guards against lands far outside it
    check("A/V sync (frames vs audio)", drift <= 4.0 / fps,
          f"{fc} frames vs {adur:.3f}s audio, drift {drift * 1000:.0f}ms")

    check("faststart (moov before mdat)", moov_first(video) is True)

    db = loudness(video)
    check("loudness -14 LUFS +/-1.5", db is not None and -15.5 <= db <= -12.5, f"{db}")

    check("audio aac stereo 48k",
          a["codec_name"] == "aac" and a["channels"] == 2
          and int(a["sample_rate"]) == 48000,
          f'{a["codec_name"]} {a["channels"]}ch {a["sample_rate"]}')

    dur = float(fmt["format"]["duration"])
    check("duration 5-300s", 5 <= dur <= 300, f"{dur:.1f}s")

    if cover:
        c = probe(cover)
        cv = next((s for s in c.get("streams", []) if s["codec_type"] == "video"), None)
        ok = cv is not None and (not (W and H) or (cv["width"] == W and cv["height"] == H))
        check("cover valid image, matches frame", ok,
              f'{cv["width"]}x{cv["height"]}' if cv else "unreadable")

    fails = 0
    for name, ok, detail in results:
        mark = "PASS" if ok else "FAIL"
        if not ok:
            fails += 1
        print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))
    print(f"\n{'ALL CHECKS PASSED' if fails == 0 else f'{fails} CHECK(S) FAILED'}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
