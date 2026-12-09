#!/usr/bin/env python3
"""Talking-head reel builder: silence-tighten + punch-ins + b-roll cutaway + karaoke captions.

Usage: python build.py work/<reel>.json

Reads a raw head clip + word-timed JSON (+ optional b-roll), emits the finished MP4 and the
emitted .ass beside it. This is the reference implementation — copy it into the project and tune
the cfg; don't rewrite it. Every ffmpeg/libass trap in references/ffmpeg-gotchas.md is encoded
here.

RENDER AT SOURCE RESOLUTION — no upscale. Caption sizes are fractions of canvas height, so one
cfg scales to any source res. Only set canvas_w/canvas_h when the brief asks for a new frame.
"""
import json, os, subprocess, sys

CFG = json.load(open(sys.argv[1]))
HEAD, BROLL, OUT = CFG["head"], CFG.get("broll"), CFG["out"]
WORDS = json.load(open(CFG["words"]))
if isinstance(WORDS, dict) and "segments" in WORDS:      # accept transcribe.py output directly
    WORDS = [{"w": wd.get("word", ""), "s": wd.get("start"), "e": wd.get("end"),
              "p": wd.get("p", 1.0)}
             for seg in WORDS["segments"] for wd in seg.get("words", [])]

_iw, _ih = CFG["head_wh"]
W = CFG.get("canvas_w", _iw) & ~1
H = CFG.get("canvas_h", _ih) & ~1
FPS = CFG.get("fps", 30)
CAP_SIZE = CFG.get("cap_size", round(H * 0.029))
CAP_MV   = CFG.get("cap_mv",   round(H * 0.188))
HEAD_MV  = CFG.get("head_mv",  round(H * 0.112))
FIT = f"scale={W}:{H}:flags=lanczos,setsar=1:1"   # exact canvas; no-op when W,H == source

# ---------- pick the encoder this machine's ffmpeg actually has ----------
def pick_encoder(cfg):
    if cfg.get("encoder"):
        return cfg["encoder"]
    r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    have = r.stdout or ""
    for enc in ("h264_nvenc", "h264_videotoolbox", "libx264"):
        if enc in have:
            return enc
    return "libx264"

ENCODER = pick_encoder(CFG)
BITRATE = CFG.get("bitrate", "8M")

# ---------- 1. silence-tighten: keep-segments from silences list ----------
sil = CFG["silences"]                      # [[start,end],...] source-time
pad = CFG.get("pad", 0.10)                 # keep this much silence either side of a cut (softens jump cuts)
dur = CFG.get("trim_out", CFG["head_dur"])
keep, cur = [], CFG.get("trim_in", 0.0)
for s, e in sil:
    if e - s <= CFG.get("min_gap", 0.35) or s >= dur - 0.15: continue
    cut_s, cut_e = min(dur, s + pad), max(cur, e - pad)
    # word-guard: never clip a confident word mid-syllable — pull the cut to its edge
    for wi, w in enumerate(WORDS):
        if w["p"] < CFG.get("guard_p", 0.9) and wi not in (0, len(WORDS) - 1): continue
        if w["s"] < cut_s < w["e"]: cut_s = max(cut_s, w["e"])
        if w["s"] < cut_e < w["e"]: cut_e = min(cut_e, w["s"])
    if cut_s >= cut_e - 0.05:              # silence sits inside a spoken word → it's speech, don't cut
        continue
    if cut_s > cur and cut_s < dur: keep.append([cur, min(cut_s, dur)])
    cur = max(cur, min(cut_e, dur))
if cur < dur: keep.append([cur, dur])
keep = [[a, b] for a, b in keep if b - a >= 0.15]

# ---------- 2. b-roll cutaway window (source time on head) ----------
bw = CFG.get("broll_window")               # [start,end] source-time; picture replaced, audio continues
b_pieces_total = 0.0
segs = []                                  # per keep-seg: list of (kind, a, b)
for a, b in keep:
    if not bw or b <= bw[0] or a >= bw[1]:
        segs.append([("h", a, b)]); continue
    o1, o2 = max(a, bw[0]), min(b, bw[1])
    parts = []
    if o1 - a >= 0.10: parts.append(("h", a, o1))
    parts.append(("b", o1, o2)); b_pieces_total += o2 - o1
    if b - o2 >= 0.10: parts.append(("h", o2, b))
    segs.append(parts)

# cumulative map source->timeline (audio timeline = kept head audio)
cum, t0 = [], 0.0
for a, b in keep: cum.append((a, b, t0)); t0 += b - a
TOTAL = t0
def to_tl(s):
    for a, b, o in cum:
        if a - 1e-6 <= s <= b + 1e-6: return o + (s - a)
    return None
def to_tl_clamp(ws, we):
    """Map a word's [s,e] onto the timeline, clamped into the keep-segment it lives in. None if fully cut."""
    for a, b, o in cum:
        if we >= a - 0.35 and ws <= b + 0.35:
            s = min(max(ws, a), b); e = min(max(we, a), b)
            if e - s < 0.04: e = min(s + 0.04, b)
            return o + (s - a), o + (e - a)
    return None

# ---------- 3. ASS karaoke ----------
def fm(x):
    x = max(0.0, x); return f"{int(x//3600):01}:{int(x%3600//60):02}:{x%60:05.2f}"
def esc(x): return x.replace("{", "").replace("}", "").replace("\\", "")

groups, buf = [], []
for w in WORDS:
    if to_tl(w["s"]) is None: continue
    buf.append(w)
    if len(buf) >= CFG.get("wpl", 4) or w["w"].rstrip().endswith((".", "!", "?", ",", ";")):
        groups.append(buf); buf = []
if buf: groups.append(buf)

lines = []
for g in groups:
    span0 = to_tl_clamp(g[0]["s"], g[0]["e"])
    spanN = to_tl_clamp(g[-1]["s"], g[-1]["e"])
    if not span0 or not spanN: continue
    st, en = span0[0], max(spanN[1], span0[0] + 0.15)
    mapped = []
    for w in g:
        sp = to_tl_clamp(w["s"], w["e"])
        if sp: mapped.append((sp[0], sp[1], w["w"].strip()))
    if not mapped: continue
    st = min(m[0] for m in mapped); en = max(m[1] for m in mapped); en = max(en, st + 0.15)
    if CFG.get("karaoke", True):
        body, prev = "", st
        for ws, we, tok in mapped:
            gap = max(0, int((ws - prev) * 100)); dur_ = max(1, int((we - ws) * 100))
            if gap: body += "{\\kf%d}" % gap
            if body and not tok.startswith((".", "!", "?", ",", ";", ":")): body += " "
            body += "{\\kf%d}%s" % (dur_, tok)
            prev = max(prev, we)
    else:  # static short phrase: whole line appears at once
        body = ""
        for ws, we, tok in mapped:
            if body and not tok.startswith((".", "!", "?", ",", ";", ":")): body += " "
            body += tok
    # \shad0 kills the mis-parsed drop-shadow blob (reads as a black pill); \bord = thin black outline
    lines.append(f"Dialogue: 0,{fm(st)},{fm(en)},Default,,0,0,{CAP_MV},,{{\\an2\\shad0\\bord{CFG.get('cap_outline',4)}\\3c&H00000000}}{body}")
if CFG.get("headline"):
    lines.append(f"Dialogue: 1,0:00:00.00,{fm(TOTAL)},Default,,0,0,{HEAD_MV},,{{\\an8\\fad(200\\,200)\\c&H002EE6FF\\fnPoppins Bold\\fs{round(H*0.029)}}}{esc(CFG['headline'])}")

ACC = CFG.get("cap_accent", "&H00FFFFFF")

# ---------- 3b. sticky-note callout tags (white rounded box, dark text) ----------
_callouts = sorted(CFG.get("callouts", []), key=lambda c: c["src_start"])
if _callouts:
    from PIL import ImageFont

    def _tag_font(px):
        p = CFG.get("tag_font_path") or "Poppins-SemiBold.ttf"
        if not os.path.exists(os.path.expanduser(p)):
            # look in the fontsdir, then the usual font dirs
            for d in (CFG.get("fontsdir", ""), os.path.expanduser("~/.local/share/fonts"),
                      os.path.expanduser("~/.fonts"), "/Library/Fonts",
                      str(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"))):
                cand = os.path.join(d, os.path.basename(p)) if d else ""
                if cand and os.path.exists(cand):
                    p = cand; break
        return ImageFont.truetype(os.path.expanduser(p), px)

    _prev_bottom = round(H * CFG.get("tag_y0", 0.175))   # first tag's top edge
    for c in _callouts:
        tl = to_tl_clamp(c["src_start"], c["src_start"] + 0.01)
        if tl is None:
            continue
        st = tl[0]
        fs = round(H * c.get("size", 0.0295))
        f = _tag_font(fs)
        padx, pady = round(fs * 0.5), round(fs * 0.32)
        k = round(0.4477 * max(4, round(fs * 0.35)))      # bezier corner approx
        r = max(4, round(fs * 0.35))
        line_h = round(fs * 1.25)
        gap = round(H * 0.014)
        maxw = round(W * 0.62)
        rows, cur = [], ""
        for wd in c["text"].split():
            t = (cur + " " + wd).strip()
            if f.getbbox(t)[2] <= maxw or not cur:
                cur = t
            else:
                rows.append(cur); cur = wd
        rows.append(cur)
        tw = max(f.getbbox(t)[2] for t in rows)
        bh = len(rows) * line_h + 2 * pady
        bw_ = tw + 2 * padx
        by = c.get("y")
        by = round(H * by) if by is not None else _prev_bottom
        _prev_bottom = by + bh + gap
        bx = round(W * c.get("x", 0.075))
        path = (f"m {r} 0 l {bw_-r} 0 b {bw_} 0 {bw_} {r-k} {bw_} {r} "
                f"l {bw_} {bh-r} b {bw_} {bh-k} {bw_-k} {bh} {bw_-r} {bh} "
                f"l {r} {bh} b {k} {bh} 0 {bh-k} 0 {bh-r} "
                f"l 0 {r} b 0 {k} {k} 0 {r} 0")
        lines.append(f"Dialogue: 2,{fm(st)},{fm(TOTAL)},Default,,0,0,0,,"
                     f"{{\\an7\\pos({bx},{by})\\p1\\c&HFFFFFF&\\bord0\\shad0\\fad(150\\,0)}}{path}{{\\p0}}")
        for li, row in enumerate(rows):
            ty = by + pady + li * line_h - round(fs * 0.24)
            lines.append(f"Dialogue: 3,{fm(st)},{fm(TOTAL)},Default,,0,0,0,,"
                         f"{{\\an7\\pos({bx + padx},{ty})\\fn{CFG.get('tag_font','Poppins SemiBold')}\\fs{fs}\\c&H000000&\\bord0\\shad0\\fad(150\\,0)\\b0}}{row}")

ass = f"""[Script Info]
PlayResX: {W}
PlayResY: {H}
StyleFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,Strikeout,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding

[V4+ Styles]
Style: Default,{CFG.get('cap_font','Poppins Medium')},{CAP_SIZE},&H00FFFFFF,{ACC},&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,{CFG.get('cap_outline',4)},0,2,10,10,{CAP_MV},1

[Events]
""" + "\n".join(lines) + "\n"

ass_path = OUT + ".ass"
os.makedirs(os.path.dirname(ass_path) or ".", exist_ok=True)
open(ass_path, "w").write(ass)

# ---------- 4. filtergraph ----------
IW, IH = CFG["head_wh"]
# DISTORTION-FREE: crop a centred region that PRESERVES the source pixel aspect (IW/z x IH/z),
# then uniform-scale to canvas height and centre-pad width. Never a non-uniform scale.
def cropf(z, cx, cy):
    cw = max(2, round(IW / z)) & ~1
    ch = max(2, round(IH / z)) & ~1
    x = int((IW - cw) * cx); y = int((IH - ch) * cy)
    x = max(0, min(IW - cw, x)) & ~1; y = max(0, min(IH - ch, y)) & ~1
    return f"crop={cw}:{ch}:{x}:{y}"

n_h = sum(1 for seg in segs for k, a, b in seg if k == "h")
n_a = len(segs)
vf = []
if n_h > 1:
    vf.append(f"[0:v]split={n_h}" + "".join(f"[vin{i}]" for i in range(n_h)))
if n_a > 1:
    vf.append(f"[0:a]asplit={n_a}" + "".join(f"[ain{i}]" for i in range(n_a)))
vparts, aparts, bi = [], [], 0
zmap = sorted(CFG.get("zooms", []))          # list of [src_start, zoom, cx, cy]
def zoom_for(a):
    cur = (1.0, 0.5, 0.42)
    for lo, z, cx, cy in zmap:
        if a >= lo: cur = (z, cx, cy)
    return cur

hi = 0
ai = 0
bcur = CFG.get("broll_in", 0.0)
for seg in segs:
    for kind, a, b in seg:
        lab = f"v{bi}"; bi += 1
        if kind == "h":
            z, cx, cy = zoom_for(a)
            zc = cropf(z, cx, cy) if z != 1.0 else "null"
            src = f"[vin{hi}]" if n_h > 1 else "[0:v]"; hi += 1
            vf.append(f"{src}trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS,fps={FPS},{zc},"
                      f"{FIT},format=yuv420p[{lab}]")
        else:
            sp = CFG.get("broll_speed", 1.1)
            bs = bcur; bcur += (b - a) * sp   # consume window*speed of source; setpts divides back
            vf.append(f"[1:v]trim={bs:.3f}:{min(bs + (b-a)*sp, CFG.get('broll_dur', 11.8)):.3f},"
                      f"setpts=(PTS-STARTPTS)/{sp},fps={FPS},{cropf(1.06,0.5,0.45)},"
                      f"{FIT},format=yuv420p[{lab}]")
        vparts.append(f"[{lab}]")
    # audio: whole keep-seg once
    a, b = seg[0][1], seg[-1][2]
    alab = f"a{bi}"; bi += 1
    asrc = f"[ain{ai}]" if n_a > 1 else "[0:a]"; ai += 1
    vf.append(f"{asrc}atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,"
               f"aformat=sample_fmts=fltp:channel_layouts=stereo:sample_rates=48000[{alab}]")
    aparts.append(f"[{alab}]")

vf.append("".join(vparts) + f"concat=n={len(vparts)}:v=1:unsafe=1[vcat]")
vf.append("".join(aparts) + f"concat=n={len(aparts)}:v=0:a=1:unsafe=1[acat]")
grade = CFG.get("grade") or ("eq=brightness=0.02:contrast=1.07:saturation=1.06:gamma=1.12,"
                             "unsharp=5:5:0.5:5:5:0.3")
fontsdir = CFG.get("fontsdir")
def fquote(p):
    """Quote a path for a filtergraph option value: quotes protect , ; [ ] at graph level,
    \\: protects the drive colon at option level. Verified against ffmpeg on Windows/macOS shapes."""
    return "'" + str(p).replace("\\", "/").replace(":", r"\:").replace("'", r"'\''") + "'"
assf = f"ass={fquote(ass_path)}" + (f":fontsdir={fquote(fontsdir)}" if fontsdir else "")
vf.append(f"[vcat]{grade},{assf},format=yuv420p[vout]")
vf.append("[acat]highpass=f=90:poles=2,anlmdn=s=1.5:p=0.002:r=0.006:m=11,"
          "deesser,acompressor=threshold=0.12:ratio=3:attack=5:release=120:makeup=2.5,"
          "loudnorm=i=-14:tp=-1.5:lra=11:linear=false,"
          "aformat=sample_fmts=fltp:channel_layouts=stereo:sample_rates=48000[aout]")

cmd = ["ffmpeg", "-hide_banner", "-v", "error", "-stats", "-i", HEAD]
if BROLL: cmd += ["-stream_loop", "0", "-i", BROLL]
venc = {"h264_nvenc": ["-c:v", "h264_nvenc", "-rc", "vbr", "-b:v", BITRATE,
                       "-maxrate", CFG.get("maxrate", "12M"), "-bufsize", "16M",
                       "-g", str(FPS * 2), "-profile:v", "high"],
        "h264_videotoolbox": ["-c:v", "h264_videotoolbox", "-b:v", BITRATE,
                              "-maxrate", CFG.get("maxrate", "12M"), "-profile:v", "high"],
        }.get(ENCODER, ["-c:v", "libx264", "-preset", CFG.get("preset", "medium"),
                        "-b:v", BITRATE, "-maxrate", CFG.get("maxrate", "12M"),
                        "-bufsize", "16M", "-g", str(FPS * 2), "-profile:v", "high"])
cmd += ["-filter_complex", ";".join(vf), "-map", "[vout]", "-map", "[aout]"] + venc + \
       ["-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-y", OUT]
os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
r = subprocess.run(cmd, capture_output=True, text=True)
if r.returncode != 0:
    print(r.stderr[-4000:]); sys.exit(1)
print(f"OK {OUT} encoder={ENCODER} timeline={TOTAL:.2f}s kept={len(keep)}segs broll_pieces={b_pieces_total:.2f}s")
