"""
Promo Maker (free) - short promo videos from provided campaign footage.
------------------------------------------------------------------------
Built for the Nilo campaign, works for any "footage + voiceover" brief.

Put footage in one folder (e.g. D:\\Clipping\\nilo):
  *intro* / *google* / *search*   -> phone intro (Google search)          [optional]
  *website* / *landing* / *site*  -> landing page                         [optional]
  any other video                 -> game / product footage (1 or more)
  logo.png                        -> shown on the end card                [optional]

Usage:
  python promo_maker.py D:\\Clipping\\nilo --format powerful --game "shooter" -n 3

Formats: powerful | cooked | oneprompt | random
Output:  <folder>\\out\\<format>_<n>.mp4  + .txt (caption, hashtags, pinned comment)

Free voice: edge-tts (Microsoft neural voices, no account). Fallback: Windows built-in voice.
"""

import argparse
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import clipper  # noqa: E402  (reuse caption styles + whisper)

VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".avi")
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")
W, H, FPS = 1080, 1920, 30

# Each format: several script variants. {game} = what kind of game the footage shows.
# Lines are honest about what the footage shows (a real prompt -> a real playable game).
SCRIPTS = {
    "powerful": [
        {"hook": "Powerful websites you didn't know existed",
         "intro": "Here's a powerful website you probably didn't know existed.",
         "website": "It's called Nilo, and it turns your ideas into games you can actually play.",
         "game": "I typed one sentence describing a game, and it actually built it. And this is playable. From one prompt.",
         "end": "Try Nilo for free. Link in bio."},
        {"hook": "This website should be illegal",
         "intro": "This website should honestly be illegal.",
         "website": "Nilo lets you make a full game just by describing it.",
         "game": "I described a game in one sentence. This is what it gave me. And yes, it's playable.",
         "end": "Nilo is free to try. Link in my bio."},
    ],
    "cooked": [
        {"hook": "Game developers are cooked",
         "intro": "Game developers are officially cooked.",
         "website": "This AI called Nilo makes playable games from a single prompt.",
         "game": "I described a game in one sentence, and look at this. I can actually play it. I didn't write a single line of code.",
         "end": "You can try Nilo for free. Link's in my bio."},
        {"hook": "Nilo is going to make gamedevs jobless",
         "intro": "Nilo is about to make game devs jobless.",
         "website": "You just type what game you want.",
         "game": "Seconds of typing, and this is the result. This is actually playable.",
         "end": "Go try Nilo for free. Link in bio."},
    ],
    "oneprompt": [
        {"hook": "Can AI make a {game} game in ONE prompt?",
         "intro": "Can AI make a full {game} game in one prompt?",
         "website": "I tried this website called Nilo to find out.",
         "game": "One prompt. That's all I gave it. And it built this, and I can actually play it.",
         "end": "Try Nilo yourself, it's free. Link in bio."},
    ],
}

CAPTIONS = [
    "Nilo is an insane new way to make games 🤯",
    "Nilo is going to make gamedevs jobless 😭",
    "I made this game with ONE prompt using Nilo 🎮",
    "Game developers are cooked… made with Nilo 💀",
]
HASHTAGS = "#gamedev #nilo #ai #gaming"
PINNED = "Made with Nilo (nilo.io) - you can try it for free 👇"

VOICES = ["en-US-AndrewNeural", "en-US-GuyNeural", "en-US-ChristopherNeural", "en-US-BrianNeural"]


def log(m):
    print(f"[promo] {m}", flush=True)


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-800:])
    return r


def duration(path):
    return clipper.probe_duration(path)


# ----------------------------------------------------------------- footage
def find_footage(folder):
    vids = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT)
    intro = website = None
    games = []
    for p in vids:
        n = p.name.lower()
        if any(k in n for k in ("intro", "google", "search")):
            if intro is None:
                intro = p                      # extra Google/search clips are NOT gameplay -> skipped
        elif website is None and any(k in n for k in ("website", "landing", "site")):
            website = p
        else:
            games.append(p)
    logo = next((p for p in sorted(folder.iterdir())
                 if p.suffix.lower() in IMG_EXT and "logo" in p.name.lower()), None)
    return intro, website, games, logo


# ----------------------------------------------------------------- voice
def tts_edge(text, voice, out_mp3, rate="+6%"):
    import edge_tts

    async def go():
        await edge_tts.Communicate(text, voice, rate=rate).save(str(out_mp3))
    asyncio.run(go())


def tts_windows(text, out_wav):
    import pyttsx3
    eng = pyttsx3.init()
    eng.setProperty("rate", 185)
    eng.save_to_file(text, str(out_wav))
    eng.runAndWait()


def make_voice(text, voice, base):
    """Text -> 44.1k mono wav. Returns path."""
    wav = base.with_suffix(".wav")
    try:
        mp3 = base.with_suffix(".mp3")
        tts_edge(text, voice, mp3)
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-ar", "44100", "-ac", "1", str(wav)])
        return wav
    except Exception as e:
        log(f"Online voice failed ({str(e)[:80]}), using Windows voice ...")
    tmp = base.with_name(base.name + "_raw.wav")
    tts_windows(text, tmp)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp), "-ar", "44100", "-ac", "1", str(wav)])
    return wav


# ----------------------------------------------------------------- video pieces
SDR_TAGS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
_HDR = {}


def to_sdr(src):
    """Filter prefix that converts HDR phone footage (iPhone HLG / HDR10) to normal SDR colours.
    Without this, iPhone videos come out washed-out white or over-saturated."""
    if src not in _HDR:
        try:
            r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=color_transfer,color_primaries", "-of", "default=nw=1", str(src)],
                               capture_output=True, text=True)
            trc = re.search(r"color_transfer=(\S+)", r.stdout)
            trc = trc.group(1) if trc else ""
        except Exception:
            trc = ""
        if trc in ("arib-std-b67", "smpte2084"):
            _HDR[src] = (f"zscale=tin={'arib-std-b67' if trc == 'arib-std-b67' else 'smpte2084'}"
                         ":min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=203,format=gbrpf32le,"
                         "zscale=p=bt709,tonemap=tonemap=mobius:desat=0:param=0.3,"
                         "zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")
        else:
            _HDR[src] = "format=yuv420p,"
    return _HDR[src]


def piece_phone(src, dur, out):
    """Phone footage (landscape 4K of a monitor): centre crop to 9:16, hold last frame if short."""
    vf = (f"{to_sdr(src)}scale=-2:{H},crop={W}:{H},fps={FPS},setsar=1,"
          f"tpad=stop_mode=clone:stop_duration={dur + 1:.2f},trim=duration={dur:.2f},setpts=PTS-STARTPTS")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", vf, "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", *SDR_TAGS, str(out)])


def piece_screen(src, dur, out, start=0.0, speed=1.0, zoom=1.35, dark=False):
    """Screen recording: zoomed-in centre over a blurred copy. dark=True for the end card."""
    srcdur = duration(src)
    need = dur * speed
    if srcdur and start + need > srcdur:
        start = max(0.0, srcdur - need)
    fgw = int(W * zoom) // 2 * 2
    bg = f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=25:2"
    if dark:
        bg += ",eq=brightness=-0.25"
        fc = f"[0:v]{to_sdr(src)}setpts=PTS/{speed},fps={FPS},setsar=1[a];{bg},trim=duration={dur:.2f},setpts=PTS-STARTPTS[v]"
    else:
        fc = (f"[0:v]{to_sdr(src)}setpts=PTS/{speed},fps={FPS},setsar=1,split=2[a][b];{bg}[bg];"
              f"[b]scale={fgw}:-2,crop={W}:ih[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,"
              f"tpad=stop_mode=clone:stop_duration={dur + 1:.2f},trim=duration={dur:.2f},setpts=PTS-STARTPTS[v]")
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", str(src),
         "-filter_complex", fc, "-map", "[v]", "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", *SDR_TAGS, str(out)])


# ----------------------------------------------------------------- captions
def word_times(voice_wav, script_segments):
    """Word timings for captions: Whisper on the voice, else spread script words evenly."""
    try:
        clipper.add_cuda_dll_dirs()
        for dev in ("cuda", "cpu"):
            try:
                segs, _ = clipper.run_whisper(voice_wav, "small", "en", dev)
                break
            except Exception:
                if dev == "cpu":
                    raise
        words = [{"w": w.word.strip(), "s": w.start, "e": w.end} for s in segs for w in (s.words or [])]
        if words:
            for w in words:                    # Whisper hears "Nilo" as "Neelo"/"Kneelo" -> fix brand name
                w["w"] = re.sub(r"(?i)\b(k?nee?l[oe]w?|nilo|neilo|kneel?o)\b", "Nilo", w["w"])
            return words
    except Exception as e:
        log(f"Whisper timing failed ({str(e)[:60]}), using estimated timing.")
    words = []
    for t0, t1, text in script_segments:
        ws = text.split()
        if not ws:
            continue
        total = sum(len(w) + 2 for w in ws)
        span = (t1 - t0) - 0.3
        t = t0
        for w in ws:
            d = span * (len(w) + 2) / total
            words.append({"w": w, "s": t, "e": t + d * 0.9})
            t += d
    return words


def build_ass(words, hook, hook_end, end_t0, total, path, color, logo):
    lines = [clipper.ass_header("blur", color)]
    hook = clipper.clean_text(hook)
    if hook:
        lines.append(f"Dialogue: 3,{clipper.ass_time(0)},{clipper.ass_time(hook_end)},Hook,,0,0,0,,"
                     f"{{\\an8\\pos(540,250)}}{hook}\n")
    y = 1480
    body = [w for w in words if w["s"] < end_t0 - 0.05]
    for i, w in enumerate(body):
        a = w["s"]
        b = body[i + 1]["s"] if i + 1 < len(body) else min(w["e"] + 0.25, end_t0)
        if b - a > 1.2:
            b = max(w["e"] + 0.25, a + 0.3)
        b = max(b, a + 0.12)
        txt = clipper.clean_text(w["w"]).upper().strip(".,!?;:\"")
        if not txt:
            continue
        sc = 100 if len(txt) <= 9 else max(55, int(100 * 9 / len(txt)))
        lines.append(f"Dialogue: 1,{clipper.ass_time(a)},{clipper.ass_time(b)},Word,,0,0,0,,"
                     f"{{\\an5\\pos(540,{y})\\fscx{int(sc*0.7)}\\fscy{int(sc*0.7)}"
                     f"\\t(0,80,\\fscx{sc}\\fscy{sc})}}{txt}\n")
    ty = 1080 if logo else 900
    lines.append(f"Dialogue: 6,{clipper.ass_time(end_t0)},{clipper.ass_time(total)},End,,0,0,0,,"
                 f"{{\\an5\\pos(540,{ty})\\fad(200,0)\\fs120}}TRY NILO\\N{{\\fs90}}FOR FREE\\N"
                 f"{{\\fs64\\c{clipper.ass_color(color)}}}nilo.io  |  link in bio\n")
    Path(path).write_text("".join(lines), encoding="utf-8")


# ----------------------------------------------------------------- one video
def make_one(folder, fmt, variant, game, voice, color, music, idx, work, out_dir):
    intro, website, games, logo = find_footage(folder)
    if not games:
        sys.exit(f"No game footage found in {folder}")
    sc = {k: v.replace("{game}", game) for k, v in variant.items()}

    parts = []  # (kind, text, src)
    if intro:
        parts.append(("phone", sc["intro"], intro))
    else:
        parts.append(("screen", sc["intro"], games[0]))
    parts.append(("phone" if website and website.suffix.lower() == ".mov" else "screen",
                  sc["website"], website or games[0]))
    parts.append(("game", sc["game"], random.choice(games)))
    parts.append(("end", sc["end"], parts[-1][2]))

    pieces, voices, segs = [], [], []
    t = 0.0
    for k, (kind, text, src) in enumerate(parts):
        log(f"  [{k + 1}/{len(parts)}] voice: {text[:60]}...")
        v = make_voice(text, voice, work / f"v{idx}_{k}")
        vd = duration(v)
        dur = vd + (0.25 if kind != "end" else 0.6)
        if kind == "end":
            dur = max(dur, 2.5)
        pc = work / f"p{idx}_{k}.mp4"
        if kind == "phone":
            piece_phone(src, dur, pc)
        elif kind == "game":
            # first the prompt being typed (sped up), then jump into real gameplay
            sd = duration(src)
            a_len = min(3.5, dur * 0.35)
            pa = work / f"p{idx}_{k}a.mp4"
            piece_screen(src, a_len, pa, start=0.0, speed=3.0)
            pieces.append(pa)
            jump = min(max(15.0, sd * 0.2), max(0.0, sd - (dur - a_len) - 1))
            piece_screen(src, dur - a_len, pc, start=jump, speed=1.0)
        elif kind == "end":
            piece_screen(src, dur, pc, start=min(30.0, max(0.0, duration(src) - dur - 1)), dark=True)
        else:
            piece_screen(src, dur, pc)
        padded = work / f"a{idx}_{k}.wav"
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(v), "-af", f"apad=whole_dur={dur:.3f}",
             "-ar", "44100", "-ac", "1", str(padded)])
        pieces.append(pc)
        voices.append(padded)
        segs.append((t, t + dur, text))
        t += dur
    total = t

    lst = work / f"list{idx}.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in pieces), encoding="utf-8")
    video = work / f"video{idx}.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(video)])
    alst = work / f"alist{idx}.txt"
    alst.write_text("".join(f"file '{p.as_posix()}'\n" for p in voices), encoding="utf-8")
    voice_wav = work / f"voice{idx}.wav"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(alst),
         "-ar", "16000", "-ac", "1", str(voice_wav)])

    log("  timing captions ...")
    words = word_times(voice_wav, segs)
    ass = work / f"cap{idx}.ass"
    end_t0 = segs[-1][0]
    build_ass(words, sc["hook"], segs[0][1], end_t0, total, ass, color, logo)

    name = f"{fmt}_{idx:02d}"
    out = out_dir / f"{name}.mp4"
    inputs = ["-i", str(video), "-i", str(voice_wav)]
    fc = f"[0:v]ass={ass.name}"
    vlabel = "[v]"
    if logo:
        inputs += ["-loop", "1", "-i", str(logo)]
        fc += (f"[v0];[2:v]scale=360:-1,format=rgba[lg];[v0][lg]overlay=(W-w)/2:560:"
               f"enable='gte(t,{end_t0:.2f})'[v]")
    else:
        fc += "[v]"
    if music:
        mi = len(inputs) // 2
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        fc += (f";[{mi}:a]volume=0.12,atrim=duration={total:.2f}[m];"
               f"[1:a]volume=1.4[vo];[vo][m]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        fc += ";[1:a]volume=1.4[a]"
    a_in = "[a]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", fc,
                    "-map", vlabel, "-map", a_in, "-t", f"{total:.2f}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    *SDR_TAGS, "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)],
                   cwd=work, check=True)

    txt = [f"CAPTION: {random.choice(CAPTIONS)} {HASHTAGS}",
           f"PINNED COMMENT: {PINNED}",
           f"BIO (required): Using Nilo to build & play games",
           "", "VOICEOVER SCRIPT:"] + [f"- {s[2]}" for s in segs]
    (out_dir / f"{name}.txt").write_text("\n".join(txt), encoding="utf-8")
    log(f"  -> {out.name}  ({total:.0f}s)")
    return out


def main():
    ap = argparse.ArgumentParser(description="Free promo video maker")
    ap.add_argument("folder", help="footage folder, e.g. D:\\Clipping\\nilo")
    ap.add_argument("--format", default="random", help="powerful | cooked | oneprompt | random")
    ap.add_argument("--game", default="video", help="what kind of game the footage shows, e.g. shooter, racing")
    ap.add_argument("-n", default="3", help="how many videos")
    ap.add_argument("--voice", default=None, help="edge-tts voice, e.g. en-US-AndrewNeural (default: random)")
    ap.add_argument("--color", default="#4ADE35")
    a = ap.parse_args()
    clipper.need("ffmpeg")

    folder = Path(a.folder).resolve()
    if not folder.is_dir():
        sys.exit(f"Folder not found: {folder}")
    fmt = (a.format or "random").strip().lower()
    fmts = list(SCRIPTS) if fmt.startswith("r") or fmt not in SCRIPTS else [fmt]
    n = int(clipper.as_num(a.n, 3))
    game = (a.game or "video").strip() or "video"
    if re.search(r"\bauto\b|^\s*$", game):
        game = "video"
    music_dir = ROOT / "music"
    tracks = [p for p in music_dir.iterdir() if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg")] \
        if music_dir.is_dir() else []

    out_dir = folder / "out"
    out_dir.mkdir(exist_ok=True)
    work = folder / "_work"
    work.mkdir(exist_ok=True)
    used = []
    for i in range(1, n + 1):
        f = fmts[(i - 1) % len(fmts)]
        variant = SCRIPTS[f][(i - 1) // len(fmts) % len(SCRIPTS[f])]
        voice = a.voice or VOICES[(i - 1) % len(VOICES)]
        log(f"Video {i}/{n}: format={f}, voice={voice}")
        try:
            used.append(make_one(folder, f, variant, game, voice, a.color,
                                 random.choice(tracks) if tracks else None, i, work, out_dir))
        except Exception as e:
            log(f"Video {i} failed: {e}")
    log(f"Done! {len(used)} video(s) in {out_dir}")
    if (os.name == "nt" and used) and not os.environ.get("CLIPPER_NO_OPEN"):
        os.startfile(out_dir)


if __name__ == "__main__":
    main()
