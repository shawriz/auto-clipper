"""
Free Auto-Clipper (Windows, native)
-----------------------------------
Long video -> short 9:16 clips with big burned-in captions.

Usage:
  python clipper.py auto <link or file> [-n 8] [--len 40]   fully automatic
  python clipper.py prepare <link or file>                   download + transcript only
                                                             (then Claude picks moments -> clips.json)
  python clipper.py cut <job folder>                         cut the clips listed in clips.json
  python clipper.py grid <job folder>                        save grid.jpg to find the facecam area

Every clip gets: creator credit on screen, a hook title, big captions, a "watch the full video"
end card, and swear words hidden (captions + audio).  Options: --creator, --layout facecam
--facecam x,y,w,h, --no-censor, --no-endcard.

Everything for one video lives in  jobs/<name>/
  source.mp4       the downloaded video
  transcript.txt   timestamped transcript (give this to Claude)
  words.json       word-level timings (used for captions)
  clips.json       which moments to cut
  out/             finished clips (.mp4) + post text (.txt)
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

ROOT = Path(__file__).resolve().parent.parent
JOBS = ROOT / "jobs"

HYPE_WORDS = [
    "oh my god", "omg", "no way", "what", "bro", "let's go", "lets go", "wtf",
    "holy", "insane", "crazy", "dude", "yo", "run", "help", "dead", "died",
    "noo", "wait", "look", "haha", "lol", "clip that", "clip it",
]


# ----------------------------------------------------------------- helpers
def log(msg):
    print(f"[clipper] {msg}", flush=True)


def need(cmd):
    try:
        subprocess.run([cmd, "-version"], capture_output=True, check=True)
    except Exception:
        sys.exit(f"'{cmd}' not found. Run setup.bat first, then open a NEW terminal window.")


def fmt_ts(sec):
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:04.1f}"


def parse_ts(v):
    """Accept 123.4 or '1:02:03' or '02:03.5'."""
    if isinstance(v, (int, float)):
        return float(v)
    parts = [float(p) for p in str(v).strip().split(":")]
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec


def slugify(text):
    text = re.sub(r"[^\w\- ]+", "", text, flags=re.UNICODE).strip().replace(" ", "_")
    return (text or "video")[:50]


def ydl(opts=None):
    """yt-dlp with optional login cookies: put cookies.txt (exported from your browser) in D:\\Clipping
    if YouTube ever says 'Sign in to confirm you're not a bot'."""
    import yt_dlp
    o = dict(opts or {})
    # YouTube now needs a JS "challenge solver": allow yt-dlp to fetch it (uses deno)
    o.setdefault("remote_components", ["ejs:github"])
    ck = ROOT / "data" / "cookies.txt"
    if ck.exists():
        o["cookiefile"] = str(ck)
    return yt_dlp.YoutubeDL(o)


# ----------------------------------------------------------------- step 1: get video
def get_source(src, section=None):
    """Download a link with yt-dlp, or copy-reference a local file. Returns job dir.
    section = (start_sec, end_sec) to download only part of a long VOD."""
    JOBS.mkdir(exist_ok=True)
    if os.path.isfile(src):
        job = JOBS / slugify(Path(src).stem)
        job.mkdir(exist_ok=True)
        dst = job / "source.mp4"
        if not dst.exists():
            log("Converting local file to source.mp4 ...")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src,
                            "-c", "copy", str(dst)], check=False)
            if not dst.exists() or dst.stat().st_size == 0:
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src,
                                "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac",
                                str(dst)], check=True)
        return job

    import yt_dlp
    with ydl({"quiet": True, "skip_download": True}) as y:
        info = y.extract_info(src, download=False)
    title = info.get("title") or info.get("id") or "video"
    if info.get("duration"):
        log(f"Full video length: {fmt_ts(info['duration'])}")
    if section and info.get("duration") and section[0] >= info["duration"] - 30:
        log(f"VUL TIME: start {fmt_ts(section[0])} kintu video-i {fmt_ts(info['duration'])} lomba. "
            f"Campaign er deya time/link abar check korun (vod_jobs.json).")
        sys.exit(2)
    tag = f"_{int(section[0]//60)}m-{int(section[1]//60)}m" if section else ""
    job = JOBS / (slugify(title)[:44] + tag)
    lk = job / "link.txt"
    if lk.exists() and not lk.read_text(encoding="utf-8").startswith(src):   # same title, other video
        import hashlib
        job = JOBS / (slugify(title)[:36] + "_" + hashlib.md5(src.encode()).hexdigest()[:6] + tag)
    job.mkdir(exist_ok=True)
    handle = info.get("uploader_id") or ""
    meta = {"creator": handle if handle.startswith("@") else (info.get("channel") or info.get("uploader") or ""),
            "channel": info.get("channel") or "", "title": title,
            "url": info.get("webpage_url") or src}
    (job / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    dst = job / "source.mp4"
    if dst.exists():
        log(f"Already downloaded: {dst}")
        return job
    log(f"Downloading: {title}")
    opts = {
        "format": "bv*[height<=1080]+ba/b[height<=1080]/b",
        "merge_output_format": "mp4",
        "outtmpl": str(job / "source.%(ext)s"),
        "quiet": False,
        "noprogress": False,
    }
    if section:
        from yt_dlp.utils import download_range_func
        opts["download_ranges"] = download_range_func(None, [section])
        log(f"Downloading only {fmt_ts(section[0])} -> {fmt_ts(section[1])}")
    with ydl(opts) as y:
        y.download([src])
    if not dst.exists():  # merged into another container
        found = [p for p in job.glob("source.*") if p.suffix != ".part"]
        if found:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(found[0]),
                            "-c", "copy", str(dst)], check=True)
    if not dst.exists() or dst.stat().st_size == 0:
        raise RuntimeError("Download failed (no video file). If YouTube says 'not a bot', update yt-dlp: "
                           "python -m pip install -U yt-dlp")
    (job / "link.txt").write_text(src + (f"  (section {fmt_ts(section[0])}-{fmt_ts(section[1])})" if section else ""), encoding="utf-8")
    return job


# ----------------------------------------------------------------- step 2: transcribe
def add_cuda_dll_dirs():
    """On Windows, pip-installed nvidia-* wheels put DLLs in site-packages/nvidia/*/bin."""
    if os.name != "nt":
        return
    for sp in sys.path:
        for d in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(d)
                os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]
            except Exception:
                pass


def load_wav(audio_path):
    """Read our 16 kHz mono wav straight into numpy (skips PyAV, which breaks on new versions)."""
    import wave
    import numpy as np
    with wave.open(str(audio_path), "rb") as w:
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def run_whisper(audio_path, model_size, lang, device):
    from faster_whisper import WhisperModel
    compute = "int8" if device == "cpu" else "int8_float32"
    model = WhisperModel(model_size, device=device, compute_type=compute)
    segs, info = model.transcribe(
        load_wav(audio_path), language=lang, word_timestamps=True,
        vad_filter=True, beam_size=5,
    )
    out = []
    t0 = time.time()
    for s in segs:  # generator: errors (missing CUDA libs) show up here
        out.append(s)
        if len(out) % 25 == 0:
            log(f"  transcribed up to {fmt_ts(s.end)}  ({time.time() - t0:.0f}s)")
    return out, info


def transcribe(job, model_size="small", lang=None, force=False):
    words_path = job / "words.json"
    if words_path.exists() and not force:
        log("Transcript already exists, skipping.")
        return
    audio = job / "audio.wav"
    if not audio.exists():
        log("Extracting audio ...")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(job / "source.mp4"),
                        "-vn", "-ac", "1", "-ar", "16000", str(audio)], check=True)

    add_cuda_dll_dirs()
    import gpu
    segs = None
    with gpu.turn("whisper"):                 # never at the same time as LM Studio (4 GB GPU)
        for device in ("cuda", "cpu"):
            try:
                log(f"Transcribing with Whisper '{model_size}' on {device.upper()} ...")
                segs, info = run_whisper(audio, model_size, lang, device)
                break
            except Exception as e:
                if device == "cuda":
                    log(f"GPU not usable ({str(e)[:120]}). Falling back to CPU (slower but works).")
                else:
                    raise
        import gc
        gc.collect()
    words, segments = [], []
    for s in segs:
        segments.append({"s": round(s.start, 2), "e": round(s.end, 2), "text": s.text.strip()})
        for w in (s.words or []):
            words.append({"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2)})

    words_path.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
    (job / "segments.json").write_text(json.dumps(segments, ensure_ascii=False), encoding="utf-8")
    with open(job / "transcript.txt", "w", encoding="utf-8") as f:
        for s in segments:
            f.write(f"[{fmt_ts(s['s'])} - {fmt_ts(s['e'])}] {s['text']}\n")
    log(f"Transcript saved: {job / 'transcript.txt'}  ({len(segments)} lines)")


# ----------------------------------------------------------------- step 3: find highlights
def loudness_per_second(job):
    """RMS loudness (dB) for each second of audio, streamed so long VODs use little RAM."""
    import numpy as np
    sr = 8000
    p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", str(job / "audio.wav"),
                          "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         stdout=subprocess.PIPE)
    vals = []
    while True:
        chunk = p.stdout.read(sr * 2)
        if not chunk:
            break
        a = np.frombuffer(chunk, dtype=np.int16).astype(np.float32)
        rms = float(np.sqrt(np.mean(a * a)) + 1e-6)
        vals.append(20 * np.log10(rms))
    p.wait()
    return np.array(vals)


def zscore(x):
    import numpy as np
    sd = x.std()
    return (x - x.mean()) / sd if sd > 0 else x * 0


def _clip_len():
    """kit_config.json "clip_len" (default 14 s): our analytics showed 30-60 s clips get swiped away."""
    try:
        return int(json.loads((Path(__file__).resolve().parent.parent / "data" / "kit_config.json").read_text(encoding="utf-8"))
                   .get("clip_len", 14))
    except Exception:
        return 14


def find_highlights(job, n=8, length=40):
    import numpy as np
    words = json.loads((job / "words.json").read_text(encoding="utf-8"))
    segments = json.loads((job / "segments.json").read_text(encoding="utf-8"))
    loud = loudness_per_second(job)
    T = len(loud)
    if T < length + 5:
        return [{"start": 0, "end": T, "title": "Full video"}]

    wps = np.zeros(T)
    hype = np.zeros(T)
    for w in words:
        i = min(int(w["s"]), T - 1)
        wps[i] += 1
    for s in segments:
        t = s["text"].lower()
        bonus = sum(t.count(k) for k in HYPE_WORDS) + t.count("!") * 0.5
        if bonus:
            hype[min(int(s["s"]), T - 1):min(int(s["e"]) + 1, T)] += bonus

    score = zscore(loud) + 0.5 * zscore(wps) + 0.7 * zscore(hype)
    chat = chat_seconds(job, T)  # chat-spike: live chat explodes = good moment
    if chat is not None:
        chat = np.convolve(chat, np.ones(4) / 4, mode="same")
        score = score + 1.5 * zscore(chat)
    k = 8
    score = np.convolve(score, np.ones(k) / k, mode="same")
    # sponsor VOD (vod_jobs.json "must"): only seconds near a sentence that says one of these words,
    # never near "avoid" words (e.g. Puffco: puffco/hash/jar ..., not slots/blackjack)
    must = os.environ.get("CLIPPER_MUST", "").strip()
    if must:
        avoid = os.environ.get("CLIPPER_AVOID", "").strip()
        ok = np.zeros(T, dtype=bool)
        bad = np.zeros(T, dtype=bool)
        for s in segments:
            t = s["text"].lower()
            a0, a1 = int(s["s"]), int(s["e"])
            if re.search(must, t):
                ok[max(0, a0 - 3):min(T, a1 + 6)] = True
            if avoid and re.search(avoid, t):
                bad[max(0, a0 - length):min(T, a1 + length)] = True
        ok &= ~bad
        log(f"Sponsor filter: {int(ok.sum())} s of {T} s talk about it.")
        if not ok.any():
            return []
        score = np.where(ok, score - score.min() + 1, -1e9)

    picked = []
    order = np.argsort(-score)
    pre = int(length * 0.3)  # only a little build-up: the peak must come in the first seconds
    for peak in order:
        if len(picked) >= n or (picked and score[peak] <= 0):
            break  # stop when only below-average (boring) moments are left
        if picked and not must and score[peak] < 0.6 * score[order[0]]:
            break  # much weaker than this chunk's best moment -> skip, quality over quantity
        start = max(0, int(peak) - pre)
        end = min(T, start + length)
        if any(not (end + 10 <= a or start >= b + 10) for a, b, _ in picked):
            continue
        # snap to sentence boundaries so clips don't start mid-word
        starts = [s["s"] for s in segments if s["s"] <= start + 1]
        ends = [s["e"] for s in segments if s["e"] >= end - 1]
        if starts and start - starts[-1] < 6:
            start = starts[-1]
        if ends and ends[0] - end < 8:
            end = ends[0]
        peak_text = next((s["text"] for s in segments if s["s"] <= peak <= s["e"] + 1), "")
        picked.append((start, end, peak_text))

    picked.sort()
    return [{"start": round(a, 2), "end": round(b, 2),
             "title": (t[:80] if t else f"Clip at {fmt_ts(a)}")} for a, b, t in picked]


# ----------------------------------------------------------------- step 3b: AI picks (local, free)
LLM_URLS = [os.environ.get("CLIPPER_LLM_URL", ""), "http://127.0.0.1:1234/v1", "http://127.0.0.1:11434/v1"]

LLM_PROMPT = """You are an expert short-form video editor who finds viral moments for TikTok / YouTube Shorts / Reels.
Below is part of a video transcript. Each line is [start_seconds-end_seconds] text.

Find up to {k} of the BEST moments to cut as standalone vertical clips. A good clip:
- is funny, surprising, high-energy, emotional or has a clear payoff
- makes sense on its own without the rest of the video
- THE FIRST 2 SECONDS ARE EVERYTHING: start right ON the funny/shocking line or reaction, skip the setup and
  small talk before it (viewers swipe away in 2-3 seconds if nothing happens)
- starts at the beginning of a sentence and ends right after the payoff (no talking afterwards)
- is SHORT: about {length} seconds (allowed: {lo}-{hi} seconds). Shorter is better than longer.

Reply with ONLY a JSON array, no other text. Each item:
{{"start": <seconds>, "end": <seconds>, "score": <1-10 how viral>, "title": "<title like a real viewer would write it: 2-7 words, mostly lowercase, casual slang ok, say WHAT happened IN THE GAME (GTA 6 characters like lucia/jason, NPCs, cops, cars, animals), NEVER put the streamer or any real person name in the title, no emoji, no hashtags, not clickbait words like Epic/Chaos/Moment>",
"hook": "<on-screen hook, max 7 words, no emoji>", "caption": "<1 short sentence for the post caption>",
"hashtags": "<4-5 hashtags>"}}

TRANSCRIPT:
{text}
"""


def _http_json(url, payload=None, timeout=5):
    import urllib.request
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def choose_model(ids):
    """kit_config.json "ai_model" (part of the name is enough), else a small (<=4B) model:
    a big one (20B, 27B ...) does not fit a 4 GB GPU."""
    try:
        want = json.loads((ROOT / "data" / "kit_config.json").read_text(encoding="utf-8")).get("ai_model", "")
    except Exception:
        want = ""
    if want:
        hit = [i for i in ids if want.lower() in i.lower()]
        if hit:
            return hit[0]
    for pat in (r"\b(1\.5|2|3|4)b\b", r"mini|small|tiny|nano"):
        small = [i for i in ids if re.search(pat, i.lower()) and "coder" not in i.lower()]
        if small:
            return small[0]
    return ids[0]


def find_llm():
    """Return (base_url, model) of a running LM Studio / Ollama server, or None."""
    for base in [u for u in LLM_URLS if u]:
        try:
            models = _http_json(base.rstrip("/") + "/models", timeout=3).get("data", [])
            models = [m["id"] for m in models if "embed" not in m.get("id", "").lower()]
            if models:
                return base.rstrip("/"), os.environ.get("CLIPPER_LLM_MODEL") or choose_model(models)
        except Exception:
            continue
    return None


def _parse_llm_json(text):
    text = re.sub(r"(?s)<think>.*?</think>", "", text)
    a, b = text.find("["), text.rfind("]")
    if a < 0 or b <= a:
        return []
    try:
        items = json.loads(text[a:b + 1])
    except Exception:
        # small models sometimes leave trailing commas
        try:
            items = json.loads(re.sub(r",\s*([\]}])", r"\1", text[a:b + 1]))
        except Exception:
            return []
    return [x for x in items if isinstance(x, dict)]


def llm_highlights(job, n=8, length=40):
    llm = find_llm()
    if not llm:
        log("No local AI running (LM Studio / Ollama) -> using the built-in moment finder.")
        return None
    base, model = llm
    log(f"Local AI found: {model}  -> asking it for the best moments ...")
    segments = json.loads((job / "segments.json").read_text(encoding="utf-8"))
    if not segments:
        return None
    lo, hi = max(7, int(length * 0.6)), int(length * 1.6) + 4      # short clips keep viewers (stayed-to-watch)
    chunks, cur, size = [], [], 0
    for s in segments:
        line = f"[{s['s']:.1f}-{s['e']:.1f}] {s['text']}"
        if cur and size + len(line) > 3000:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        chunks.append(cur)
    k = max(2, min(5, -(-n * 2 // len(chunks))))
    total = segments[-1]["e"]
    found = []
    import gpu
    with gpu.turn("ai"):                      # Whisper waits; model is unloaded afterwards
        gpu.lms_load(model, 8192)             # JIT load would give only 2048 tokens (parts failed 3 Dec)
        _llm_chunks(chunks, base, model, k, length, lo, hi, total, found)
    if not found:
        log("AI gave no usable moments -> using the built-in moment finder.")
        return None
    found.sort(key=lambda c: -c["score"])
    picked = []
    for c in found:
        if len(picked) >= n:
            break
        if any(not (c["end"] <= p["start"] or c["start"] >= p["end"]) for p in picked):
            continue
        picked.append(c)
    picked.sort(key=lambda c: c["start"])
    log(f"AI picked {len(picked)} moments.")
    return picked


def _llm_chunks(chunks, base, model, k, length, lo, hi, total, found):
    for ci, lines in enumerate(chunks, 1):
        log(f"  AI reading part {ci}/{len(chunks)} ...")
        prompt = LLM_PROMPT.format(k=k, length=length, lo=lo, hi=hi, text="\n".join(lines))
        try:
            r = _http_json(base + "/chat/completions", {
                "model": model, "temperature": 0.4, "max_tokens": 700,
                "messages": [{"role": "user", "content": prompt}]}, timeout=600)
            items = _parse_llm_json(r["choices"][0]["message"]["content"])
        except Exception as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "ignore")[:160]   # LM Studio says why (e.g. context too small)
            except Exception:
                pass
            log(f"  AI failed on this part ({str(e)[:60]} {body}), skipping it.")
            continue
        for it in items:
            try:
                s, e = float(it["start"]), float(it["end"])
            except Exception:
                continue
            s, e = max(0.0, s), min(total, e)
            if e - s < lo:
                e = min(total, s + length)
            if e - s > hi:
                e = s + hi
            if e - s < 6:
                continue
            try:
                score = float(it.get("score", 5))
            except Exception:
                score = 5.0
            found.append({"start": round(s, 2), "end": round(e, 2), "score": score,
                          "title": str(it.get("title", ""))[:90], "hook": str(it.get("hook", ""))[:60],
                          "caption": str(it.get("caption", ""))[:200],
                          "hashtags": str(it.get("hashtags", ""))[:120]})


# ----------------------------------------------------------------- step 4: cut clips
BAD_WORDS = re.compile(
    r"\b(f+u+c+k+\w*|motherf\w*|sh+i+t+\w*|bullsh\w*|b+i+t+c+h+\w*|a+s+s+h+o+l+e+\w*|"
    r"d+i+c+k+(?:head|s)?|c+u+n+t+\w*|p+u+s+s+y+|n+i+g+g+\w*|wh+o+r+e+\w*|sl+u+t+\w*|"
    r"bastard\w*|goddamn\w*|retard\w*|boob\w*|booby|tits?|titties|cocaine|coke|meth|weed|"
    r"porn\w*|nudes?|naked|horny|cum|cock|rape\w*|fag\w*)\b", re.I)

# caption line MarginV (line style), word-caption centre y, hook (align, MarginV), credit (align, MarginV)
POS = {
    "split":   {"cap": 900,  "word_y": 960,  "hook": (8, 70),   "credit": (7, 30)},
    "blur":    {"cap": 560,  "word_y": 1480, "hook": (2, 1290), "credit": (8, 300)},
    "crop":    {"cap": 420,  "word_y": 1380, "hook": (8, 250),  "credit": (8, 170)},
    # face fills the top 720 px -> hook sits on the face/gameplay seam, captions inside the gameplay (not on the face)
    "facecam": {"cap": 760,  "word_y": 1060, "hook": (8, 650),  "credit": (8, 30)},
}
VIDEO_EXT = (".mp4", ".mkv", ".mov", ".webm", ".avi")


def censor_text(t):
    return BAD_WORDS.sub(lambda m: m.group(0)[0] + "*" * (len(m.group(0)) - 1), t)


def clean_text(t):
    """Drop emoji/symbols the caption font can't draw, and characters that break ASS."""
    out = "".join(ch for ch in str(t) if ord(ch) < 0x2190 and ord(ch) != 0x200D)
    return re.sub(r"\s+", " ", out).strip().replace("{", "(").replace("}", ")")


def ass_color(hexcol):
    h = hexcol.lstrip("#")
    if len(h) != 6:
        h = "4ADE35"
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def ass_header(layout, color="#4ADE35"):
    p = POS[layout]
    ha, hm = p["hook"]
    ca, cm = p["credit"]
    fmt = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
           "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
           "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 0", "",
        "[V4+ Styles]", fmt,
        f"Style: Cap,Arial,86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,7,3,2,60,60,{p['cap']},1",
        f"Style: Word,Arial Black,128,{ass_color(color)},&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,10,5,5,40,40,0,1",
        f"Style: Hook,Impact,68,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,0,0,0,0,100,100,1,0,3,12,0,{ha},80,80,{hm},1",
        f"Style: Credit,Arial,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,4,1,{ca},40,40,{cm},1",
        "Style: End,Impact,84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,6,2,5,80,80,0,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", ""])


def ass_time(t):
    t = max(0.0, t)
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def build_ass(words, start, end, path, layout="blur", hook="", creator="", censor=True,
              endcard=True, captions="word", color="#4ADE35", per_line=3):
    """Write the .ass overlay. Returns [(t0, t1), ...] audio ranges to mute (censored words)."""
    dur = end - start
    end_len = 2.2 if (endcard and creator and dur > 8) else 0.0
    body_end = dur - end_len
    mutes = []
    ws = []
    for w in words:
        if w["s"] >= start - 0.05 and w["e"] <= end + 0.05 and w["w"]:
            text = clean_text(w["w"])
            if censor and BAD_WORDS.search(text):
                text = censor_text(text)
                mutes.append((max(0, w["s"] - start - 0.05), w["e"] - start + 0.08))
            if text:
                ws.append({"w": text, "s": w["s"], "e": w["e"]})

    lines = [ass_header(layout, color)]
    if creator:
        lines.append(f"Dialogue: 3,{ass_time(0)},{ass_time(body_end)},Credit,,0,0,0,,Credit: {clean_text(creator)}\n")
    hook = clean_text(hook)
    if censor:
        hook = censor_text(hook)
    if hook:
        lines.append(f"Dialogue: 3,{ass_time(0)},{ass_time(body_end)},Hook,,0,0,0,,{hook}\n")

    if captions == "word":  # one big word at a time, popping in (the viral style)
        y = POS[layout]["word_y"]
        for i, w in enumerate(ws):
            a = w["s"] - start
            b = ws[i + 1]["s"] - start if i + 1 < len(ws) else w["e"] - start + 0.2
            if b - a > 1.2:
                b = max(w["e"] - start + 0.25, a + 0.3)
            b = max(b, a + 0.12)
            txt = w["w"].upper().strip(".,!?;:\"")
            if not txt:
                continue
            sc = 100 if len(txt) <= 9 else max(55, int(100 * 9 / len(txt)))
            lines.append(f"Dialogue: 1,{ass_time(a)},{ass_time(b)},Word,,0,0,0,,"
                         f"{{\\an5\\pos(540,{y})\\fscx{int(sc*0.7)}\\fscy{int(sc*0.7)}"
                         f"\\t(0,80,\\fscx{sc}\\fscy{sc})}}{txt}\n")
    else:  # 3 words per line
        chunks, cur = [], []
        for w in ws:
            if cur and (len(cur) >= per_line or w["s"] - cur[-1]["e"] > 0.6):
                chunks.append(cur)
                cur = []
            cur.append(w)
        if cur:
            chunks.append(cur)
        for i, c in enumerate(chunks):
            a = c[0]["s"] - start
            b = c[-1]["e"] - start
            if i + 1 < len(chunks):
                nxt = chunks[i + 1][0]["s"] - start
                if nxt - b < 0.4:
                    b = nxt
            b = max(b, a + 0.3)
            text = " ".join(w["w"] for w in c).upper()
            lines.append(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Cap,,0,0,0,,"
                         f"{{\\fscx80\\fscy80\\t(0,90,\\fscx100\\fscy100)}}{text}\n")
    if end_len:
        lines.append(f"Dialogue: 5,{ass_time(body_end)},{ass_time(dur)},End,,0,0,0,,"
                     "{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H000000&\\1a&H40&\\p1}"
                     "m 0 0 l 1080 0 1080 1920 0 1920{\\p0}\n")
        lines.append(f"Dialogue: 6,{ass_time(body_end)},{ass_time(dur)},End,,0,0,0,,"
                     f"{{\\fad(200,0)}}WATCH THE FULL VIDEO\\N{{\\fs60\\c&H3DFFC6&}}{clean_text(creator)}\n")
    Path(path).write_text("".join(lines), encoding="utf-8")
    return mutes


def detect_facecam(src, samples=12, pick=None):
    """Find a streamer's webcam overlay automatically: the face that stays in the SAME small spot
    in most frames. Returns 'x,y,w,h' percents, or None (no facecam / full-screen camera)."""
    try:
        import cv2
    except Exception:
        log("Auto facecam needs opencv: pip install opencv-python  (skipping)")
        return None
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    fw, fh = cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0, cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0
    if n <= 0:
        return None
    model = ROOT / "models" / "face_yunet.onnx"
    yunet = None
    if model.exists() and hasattr(cv2, "FaceDetectorYN"):
        yunet = cv2.FaceDetectorYN.create(str(model), "", (960, 540), 0.7, 0.3, 50)
    casc = None
    if yunet is None:
        xml = os.path.join(getattr(getattr(cv2, "data", None), "haarcascades", ""),
                           "haarcascade_frontalface_default.xml")
        casc = cv2.CascadeClassifier(xml) if os.path.exists(xml) else None
        if casc is None or casc.empty():
            log("No face model found (models\\face_yunet.onnx) - skipping auto facecam.")
            cap.release()
            return None
    dets, smalls = [], []  # per frame: normalised boxes, and the small grey frame
    for k in range(samples):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * (k + 0.5) / samples))
        ok, fr = cap.read()
        if not ok:
            continue
        H0, W0 = fr.shape[:2]
        sc = 960 / W0
        small = cv2.resize(fr, (960, int(H0 * sc)))
        gh, gw = small.shape[:2]
        if yunet is not None:
            yunet.setInputSize((gw, gh))
            _, faces = yunet.detect(small)
            faces = [] if faces is None else [tuple(f[:4]) for f in faces]
        else:
            g = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
            faces = casc.detectMultiScale(g, scaleFactor=1.1, minNeighbors=6, minSize=(22, 22))
        dets.append([(float(x) / gw, float(y) / gh, float(w) / gw, float(h) / gh) for (x, y, w, h) in faces])
        smalls.append(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype("float32"))
    cap.release()
    frames = len(dets)
    if not frames:
        return None

    def alive(box):
        """A real webcam moves a little; a face in a poster / thumbnail does not."""
        import numpy as np
        gh, gw = smalls[0].shape
        x, y, w, h = box
        x0, y0 = max(0, int(x * gw)), max(0, int(y * gh))
        x1, y1 = min(gw, int((x + w) * gw)), min(gh, int((y + h) * gh))
        if x1 - x0 < 4 or y1 - y0 < 4:
            return False
        crops = np.stack([f[y0:y1, x0:x1] for f in smalls])
        return float(np.mean(np.abs(np.diff(crops, axis=0)))) > 1.5

    # group the same face across frames (a cam stays in one spot)
    groups = []
    for fd in dets:
        for (x, y, w, h) in fd:
            cx, cy = x + w / 2, y + h / 2
            g = next((g for g in groups if abs(g["cx"] - cx) < 0.04 and abs(g["cy"] - cy) < 0.06
                      and 0.6 < g["w"] / w < 1.6), None)
            if g is None:
                groups.append({"cx": cx, "cy": cy, "w": w, "boxes": [(x, y, w, h)]})
            else:
                g["boxes"].append((x, y, w, h))
    cams = []
    for g in groups:
        bs = g["boxes"]
        if len(bs) < max(3, int(frames * 0.35)):
            continue                                  # not there most of the time = not a cam
        bs = sorted(bs, key=lambda b: b[2] * b[3])
        mid = bs[len(bs) // 2]                       # median size across the whole section
        if mid[2] > 0.16:                             # big face = full-screen camera (IRL), not an overlay
            continue
        if alive(mid):
            cams.append({"box": mid, "area": mid[2] * mid[3], "seen": len(bs)})
    if not cams:
        return None
    # Co-streams (Kai vs Speed ...) show TWO cams. The stream OWNER's cam is the bigger one
    # (checked on Kai's + Speed's own streams, 27 Nov). streamers.json "facecam_pick": left/right/biggest.
    pick = (pick or "biggest").lower()
    if pick == "left":
        cams.sort(key=lambda c: c["box"][0])
    elif pick == "right":
        cams.sort(key=lambda c: -c["box"][0])
    else:
        cams.sort(key=lambda c: (-c["area"], -c["seen"]))
    best = cams[0]["box"]
    if len(cams) > 1:
        side = lambda c: "left" if c["box"][0] + c["box"][2] / 2 < 0.5 else "right"
        by_size = sorted(c["area"] for c in cams)[::-1]
        ratio = by_size[0] / max(1e-9, by_size[1])     # how much bigger the biggest cam is
        log(f"Facecam: {len(cams)} ta cam pelam -> {side(cams[0])} er ta nilam ({pick}; "
            f"boro ta {ratio:.2f}x boro)" + ("  <- duita prai soman, clip dekhe face thik kina check koro" if ratio < 1.15 else ""))
    # crop box: face + shoulders, SAME shape as the top slot (1080x720) so nothing gets cut off later
    x, y, w, h = best
    cx, cy = x + w / 2, y + h / 2
    aspect = (fw / fh) if fh else 16 / 9
    bw = max(0.16, min(0.5, w * 4.0))
    bh = min(1.0, bw * aspect / 1.5)
    bx = min(max(0.0, cx - bw / 2), 1 - bw)
    by = min(max(0.0, cy - bh * 0.42), 1 - bh)
    return f"{bx*100:.1f},{by*100:.1f},{bw*100:.1f},{bh*100:.1f}"


def parse_facecam(v):
    """'x,y,w,h' in percent of the source frame -> fractions, or None."""
    if not v:
        return None
    parts = v if isinstance(v, (list, tuple)) else re.split(r"[,: ]+", str(v).strip())
    x, y, w, h = [min(100.0, max(0.0, float(p))) / 100 for p in parts[:4]]
    return x, y, min(w, 1 - x), min(h, 1 - y)


def video_filter(layout, facecam):
    if layout == "split":  # creator clip on top, background gameplay (input 1) below
        return ("[0:v]scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960,setsar=1[top];"
                "[1:v]scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960,setsar=1,fps=30[bot];"
                "[top]fps=30[top2];[top2][bot]vstack")
    if layout == "facecam" and facecam:  # streamer's face on top, gameplay below
        x, y, w, h = facecam
        return ("[0:v]split=2[a][b];"
                f"[a]crop=iw*{w:.4f}:ih*{h:.4f}:iw*{x:.4f}:ih*{y:.4f},"
                "scale=1080:720:force_original_aspect_ratio=increase,crop=1080:720[top];"
                "[b]scale=1080:1200:force_original_aspect_ratio=increase,crop=1080:1200[bot];"
                "[top][bot]vstack")
    if layout == "crop":  # fill screen, cut the sides
        return "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
    return ("[0:v]split=2[a][b];"  # full gameplay in the middle, blurred copy behind it
            "[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:2[bg];"
            "[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")


def clip_name(i, title, censor=True):
    """'03_This_shortcut_skips_HALF_the_map' - number keeps order and makes names unique."""
    t = clean_text(censor_text(title) if censor else title).replace("*", "")
    t = re.sub(r"[^\w\- ]+", "", t, flags=re.ASCII).strip()
    t = re.sub(r"[\s_]+", "_", t)[:60].strip("_-")
    return f"{i:02d}_{t}" if t else f"clip_{i:02d}"


OVERLAYS = ROOT / "overlays"


def find_overlay(v):
    """Overlay image for a clip: a path, or a streamer name -> overlays/<name>.png"""
    if not v:
        return None
    p = Path(v)
    if not p.is_absolute():
        p = ROOT / v
    if p.is_file():
        return p
    for ext in (".png", ".webp", ".jpg"):
        q = OVERLAYS / f"{v}{ext}"
        if q.is_file():
            return q
    return None


def _img_size(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
        w, h = r.stdout.strip().split(",")[:2]
        return int(w), int(h)
    except Exception:
        return 1, 1


def overlay_filter(path, idx):
    """Tall (9:16-ish) image = full-screen frame overlay; anything else = a banner 90% wide."""
    w, h = _img_size(path)
    if h / max(w, 1) > 1.4:
        return f"[{idx}:v]format=rgba,scale=1080:1920"
    return f"[{idx}:v]format=rgba,scale=972:-1"


def overlay_xy(path):
    w, h = _img_size(path)
    if h / max(w, 1) > 1.4:
        return "0:0"
    return "(W-w)/2:H-h-150"  # banner near the bottom, under the captions


def probe_duration(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def gameplay_files(gameplay=None):
    g = Path(gameplay) if gameplay else ROOT / "gameplay"
    if g.is_file():
        return [g]
    if g.is_dir():
        return sorted(p for p in g.iterdir() if p.suffix.lower() in VIDEO_EXT)
    return []


def cut(job, gpu_encode=False, layout=None, creator=None, censor=True, facecam=None, endcard=True,
        captions=None, color=None, gameplay=None):
    """Cut every clip in clips.json. Unless one layout is forced, each clip is made in TWO versions:
    <name>_SHORT.mp4 (normal short: blur / facecam)  and  <name>_SPLIT.mp4 (clip on top + gameplay below)."""
    import random
    clips_path = job / "clips.json"
    if not clips_path.exists():
        sys.exit(f"No clips.json in {job}")
    data = json.loads(clips_path.read_text(encoding="utf-8"))
    cfg = data if isinstance(data, dict) else {"clips": data}
    clips = cfg.get("clips", [])
    meta = {}
    if (job / "meta.json").exists():
        meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
    creator = creator or cfg.get("creator") or meta.get("creator") or ""
    source_url = cfg.get("source_url") or meta.get("url") or ""
    facecam = parse_facecam(facecam or cfg.get("facecam"))
    games = gameplay_files(gameplay or cfg.get("gameplay"))
    forced = layout or cfg.get("layout")
    if os.environ.get("CLIPPER_SHORT_ONLY"):
        forced = "facecam" if facecam else "blur"
    if forced:
        layouts = [forced]
    else:
        layouts = ["facecam" if facecam else "blur"] + (["split"] if games else [])
    if "facecam" in layouts and not facecam:
        log("No facecam area given, using 'blur' layout instead.")
        layouts = ["blur" if l == "facecam" else l for l in layouts]
    if "split" in layouts and not games:
        log("No gameplay videos in the 'gameplay' folder, skipping the split version.")
        layouts = [l for l in layouts if l != "split"] or ["blur"]
    overlay = find_overlay(cfg.get("overlay"))
    if overlay:
        log(f"Overlay: {overlay.name}")
    captions = captions or cfg.get("captions") or "word"
    color = color or cfg.get("color") or "#4ADE35"
    if "censor" in cfg and censor:
        censor = bool(cfg["censor"])
    if "endcard" in cfg and endcard:
        endcard = bool(cfg["endcard"])

    words_path = job / "words.json"
    words = json.loads(words_path.read_text(encoding="utf-8")) if words_path.exists() else []
    out = job / "out"
    out.mkdir(exist_ok=True)
    src = str((job / "source.mp4").resolve())
    log(f"Versions: {', '.join(layouts)} | Captions: {captions} | Credit: {creator or '(none)'} | "
        f"Censor: {'on' if censor else 'off'}")

    venc = (["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "23"] if gpu_encode
            else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"])
    durs = {}
    made = 0

    for i, c in enumerate(clips, 1):
        s, e = parse_ts(c["start"]), parse_ts(c["end"])
        name = clip_name(i, c.get("title", ""), censor)
        hook = c.get("hook", c.get("title", "")) if c.get("hook", True) else ""
        for lay in layouts:
            tag = "SPLIT" if lay == "split" else "SHORT"
            vname = f"{name}_{tag}"
            ass = f"{vname}.ass"
            mutes = build_ass(words, s, e, out / ass, lay, hook, creator, censor, endcard, captions, color)
            ov_in, filt = [], f"{video_filter(lay, facecam)}"
            if overlay:
                oi = 2 if lay == "split" else 1
                ov_in = ["-loop", "1", "-i", str(overlay)]
                filt += f"[base];{overlay_filter(overlay, oi)}[ov];[base][ov]overlay={overlay_xy(overlay)}:shortest=1"
            filt += f",ass={ass}[v]"
            amap = "0:a?"
            if mutes:
                cond = "+".join(f"between(t,{x:.2f},{y:.2f})" for x, y in mutes)
                filt += f";[0:a]volume=volume=0:enable='{cond}'[au]"
                amap = "[au]"
            extra_in = []
            if lay == "split":
                g = random.choice(games)
                gd = durs.setdefault(g, probe_duration(g))
                if gd > (e - s) + 5:
                    extra_in = ["-ss", f"{random.uniform(0, gd - (e - s) - 2):.2f}", "-i", str(g.resolve())]
                else:
                    extra_in = ["-stream_loop", "-1", "-i", str(g.resolve())]

            def build(enc):
                return ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{s:.2f}", "-t", f"{e - s:.2f}",
                        "-i", src, *extra_in, *ov_in, "-filter_complex", filt, "-map", "[v]", "-map", amap,
                        *enc, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-t", f"{e - s:.2f}",
                        "-movflags", "+faststart", f"{vname}.mp4"]
            log(f"Cutting {vname}  {fmt_ts(s)} -> {fmt_ts(e)}  ({e - s:.0f}s)"
                + (f"  [{len(mutes)} word(s) censored]" if mutes else ""))
            r = subprocess.run(build(venc), cwd=out)
            if r.returncode != 0 and gpu_encode:
                log("NVENC failed, retrying with CPU encoder ...")
                subprocess.run(build(["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]), cwd=out)
            made += 1
        title = censor_text(c.get("title", "")) if censor else c.get("title", "")
        post = [f"TITLE: {title}"]
        if c.get("caption"):
            post.append(f"CAPTION: {censor_text(c['caption']) if censor else c['caption']}")
        if creator and not cfg.get("no_links"):      # some campaigns: no links in the caption
            post.append(f"CREDIT: {creator}")
        if source_url and not cfg.get("no_links"):
            post.append(f"FULL VIDEO: {source_url}")
        if c.get("hashtags"):
            post.append(f"HASHTAGS: {c['hashtags']}")
        post.append(f"SOURCE TIME: {fmt_ts(s)} - {fmt_ts(e)}")
        (out / f"{name}.txt").write_text("\n".join(post), encoding="utf-8")
    log(f"Done! {made} videos ({len(clips)} clips x {len(layouts)} versions) in: {out}")
    if os.name == "nt" and not os.environ.get("CLIPPER_NO_OPEN"):
        os.startfile(out)


def grid(job, at=60):
    """Save one frame with a 10x10 grid so the facecam area can be read off as percentages."""
    dst = job / "grid.jpg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(at), "-i", str(job / "source.mp4"),
                    "-frames:v", "1", "-vf", "scale=1280:-2,drawgrid=w=iw/10:h=ih/10:t=2:c=yellow@0.9",
                    str(dst)], check=True)
    log(f"Saved {dst}  (each box = 10% of the frame)")


def find_job(name):
    job = Path(name)
    if not job.is_absolute():
        job = (JOBS / name) if (JOBS / name).exists() else (ROOT / name)
    return job


# ----------------------------------------------------------------- viral mode (YouTube live / VOD)
def chat_seconds(job, T):
    """Chat messages per second (chat.py), or None when there was no / too little chat."""
    try:
        import chat as _chat
        return _chat.per_second(job, T)
    except Exception:
        return None


def _pick_clips(job, n, length, use_ai=True):
    if os.environ.get("CLIPPER_NO_AI"):          # AI only runs in hits.py, never next to Whisper
        use_ai = False
    clips = llm_highlights(job, n, length) if use_ai else None
    if clips and chat_seconds(job, 10 ** 6) is not None:
        # chat-spike: half the clips come from where chat exploded, the rest from the AI
        hot = find_highlights(job, max(1, (n + 1) // 2), length)
        for c in hot:
            c["hook"] = False
        keep = list(hot)
        for c in clips:
            if len(keep) >= n:
                break
            if all(c["end"] + 5 <= h["start"] or c["start"] >= h["end"] + 5 for h in hot):
                keep.append(c)
        log(f"Chat spikes: {len(hot)} clip(s) picked from chat, {len(keep) - len(hot)} from AI.")
        return sorted(keep, key=lambda c: c["start"])
    if not clips:
        clips = find_highlights(job, n, length)
        for c in clips:
            c["hook"] = False
    return clips


def _ship(job, dest, do_cut):
    import shutil
    do_cut(job)
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in sorted((job / "out").iterdir()):
        if f.suffix in (".mp4", ".txt"):
            shutil.copy2(f, dest / f"{job.name[:30]}_{f.name}")
            n += f.suffix == ".mp4"
    return n


def kill_tree(p):
    """Stop a process AND everything it started (so no recorder keeps running in the background)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            import signal
            os.killpg(os.getpgid(p.pid), signal.SIGTERM)
        p.wait(timeout=20)
    except Exception:
        try:
            p.kill()
        except Exception:
            pass


def record_live(info, url, mins, idx=1):
    """Record the next `mins` minutes of a running live stream straight to a job folder."""
    stamp = time.strftime("%H%M")
    job = JOBS / f"{slugify(info.get('title') or 'live')[:40]}_live_{stamp}_{idx}"
    job.mkdir(parents=True, exist_ok=True)
    handle = info.get("uploader_id") or ""
    creator = handle if handle.startswith("@") else (info.get("channel") or info.get("uploader") or "")
    if "twitch.tv" in url:
        creator = f"twitch.tv/{channel_of(url)}"
    meta = {"creator": creator, "channel": info.get("channel") or "", "title": info.get("title") or "", "url": url}
    (job / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    out = job / "source.mp4"
    secs = int(mins * 60)
    fmts = info.get("formats") or []
    log(f"Recording the next {mins:.0f} min of the live stream ...")
    log("  (time= counter shows progress; small 'IO error' lines are normal)")
    def set_t0():  # chat-spike: when the recording started, to line chat up with the video
        meta["rec_t0"] = time.time()
        (job / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    chat_rec = None
    try:
        import chat as _chat
        chat_rec = _chat.ChatRecorder(job, url, log).__enter__()
    except Exception as e:
        log(f"  (no chat reader: {e})")
    set_t0()

    def ff(inputs, extra):
        cmd = ["ffmpeg", "-y", "-loglevel", "fatal", "-nostats" if os.environ.get("CLIPPER_QUIET") else "-stats"]
        for f in inputs:
            hdrs = "".join(f"{k}: {v}\r\n" for k, v in (f.get("http_headers") or {}).items())
            if hdrs:
                cmd += ["-headers", hdrs]
            cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_on_network_error", "1",
                    "-reconnect_delay_max", "10", "-rw_timeout", "30000000", "-i", f["url"]]
        cmd += ["-t", str(secs), *extra, "-c", "copy", str(out)]
        subprocess.run(cmd)

    def ok():
        return out.exists() and out.stat().st_size > 1_000_000

    hls = [f for f in fmts if "m3u8" in (f.get("protocol") or "") and f.get("url")]
    both = [f for f in hls if f.get("vcodec") not in (None, "none") and f.get("acodec") not in (None, "none")
            and (f.get("height") or 0) <= 1080]
    vid = [f for f in hls if f.get("vcodec") not in (None, "none") and (f.get("height") or 0) <= 1080]
    aud = [f for f in hls if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")]
    best = lambda L: max(L, key=lambda x: (x.get("height") or 0, x.get("tbr") or 0))
    if both:
        ff([best(both)], ["-bsf:a", "aac_adtstoasc"])
    elif vid and aud:
        ff([best(vid), max(aud, key=lambda x: x.get("tbr") or 0)], ["-map", "0:v:0", "-map", "1:a:0"])
    if not ok():
        # last resort: let yt-dlp record it for us, stop after `secs`
        log("  using yt-dlp to record instead ...")
        tries = [["-f", "best[height<=1080]/best", "--downloader", "native", "--hls-use-mpegts",
                  "-o", str(job / "live_rec.ts")],
                 ["-f", "bv*[height<=1080]+ba/bv*+ba", "--downloader", "ffmpeg",
                  "--merge-output-format", "mkv", "-o", str(job / "live_rec.%(ext)s")]]
        for extra in tries:
            cmd = [sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "--no-part",
                   "--remote-components", "ejs:github", *extra]
            if (ROOT / "data" / "cookies.txt").exists():
                cmd += ["--cookies", str(ROOT / "data" / "cookies.txt")]
            t0 = time.time()
            set_t0()
            if os.name == "nt":
                p = subprocess.Popen(cmd + [url], creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            else:
                p = subprocess.Popen(cmd + [url], start_new_session=True)
            try:
                p.wait(timeout=secs + 15)
            except subprocess.TimeoutExpired:
                kill_tree(p)
            got = [r for r in job.glob("live_rec*") if r.stat().st_size > 1_000_000]
            if got or time.time() - t0 > 60:
                break
            log("  that format did not work, trying video+audio separately ...")
        recs = sorted(job.glob("live_rec*"), key=lambda x: x.stat().st_size, reverse=True)
        if recs:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(recs[0]), "-t", str(secs),
                            "-c:v", "copy", "-c:a", "aac", str(out)])
            if out.exists() and out.stat().st_size > 1_000_000:
                for r in recs:
                    try:
                        r.unlink()
                    except Exception:
                        pass
    if chat_rec:
        chat_rec.__exit__(None, None, None)
    if not ok():
        kinds = sorted({(f.get("protocol") or "?") for f in fmts})
        raise RuntimeError(f"Live recording failed (formats seen: {', '.join(kinds) or 'none'}). "
                           "If you have cookies.txt, delete it and try again.")
    log(f"Recorded {fmt_ts(probe_duration(out))}")
    return job


def viral_windows(info, n, pad=25):
    """Best parts of a VOD from YouTube's 'Most replayed' heatmap: [(start, end, score)]."""
    hm = info.get("heatmap") or []
    dur = info.get("duration") or 0
    if not hm:
        return []
    hm = sorted(hm, key=lambda r: -r.get("value", 0))
    wins = []
    for r in hm:
        if len(wins) >= n:
            break
        a, b = float(r["start_time"]), float(r["end_time"])
        if a < 60 and dur > 1200:  # the very start of a long stream is just people joining
            continue
        a, b = max(0.0, a - pad), min(dur, b + pad)
        if b - a > 300:  # zoom into the middle of very wide buckets
            mid = (a + b) / 2
            a, b = mid - 150, mid + 150
        if any(not (b <= x or a >= y) for x, y, _ in wins):
            continue
        wins.append((a, b, r.get("value", 0)))
    return sorted(wins)


def viral_run(a, do_cut):
    import yt_dlp
    if not re.match(r"https?://", a.source.strip()):
        a.source = "https://" + a.source.strip()
    with ydl({"quiet": True, "skip_download": True}) as y:
        info = y.extract_info(a.source, download=False)
    title = info.get("title") or "video"
    chan = slugify(info.get("channel") or info.get("uploader") or "channel")
    dest = READY / (os.environ.get("CLIPPER_GROUP") or "viral") / chan
    status = info.get("live_status")
    os.environ["CLIPPER_NO_OPEN"] = "1"
    made = 0
    log(f"{title}  [{status}]")
    if status == "is_live":
        for k in range(1, a.repeat + 1):
            try:
                if k > 1:
                    with ydl({"quiet": True, "skip_download": True}) as y:
                        info = y.extract_info(a.source, download=False)
                    if info.get("live_status") != "is_live":
                        log("Stream ended.")
                        break
                job = record_live(info, a.source, a.mins or 15, k)
                transcribe(job, a.model, a.lang)
                clips = _pick_clips(job, a.n, a.len, not a.no_ai)
                (job / "clips.json").write_text(json.dumps(clips, indent=2, ensure_ascii=False), encoding="utf-8")
                made += _ship(job, dest, do_cut)
                log(f"Chunk {k}/{a.repeat} done - {made} clip(s) so far in {dest}")
            except Exception as e:
                log(f"Chunk {k} failed: {str(e)[:150]}")
    else:
        wins = viral_windows(info, a.n)
        if not wins:
            log("No 'Most replayed' data for this video - using the normal auto mode instead.")
            sec = None
            if (info.get("duration") or 0) > 45 * 60:
                st = as_time(a.sfrom) or 0.0
                sec = (st, st + 60 * (as_num(a.mins, 60)))
                log(f"Long video: analysing {fmt_ts(sec[0])} -> {fmt_ts(sec[1])} (use --from/--mins to change)")
            job = get_source(a.source, sec)
            transcribe(job, a.model, a.lang)
            clips = _pick_clips(job, a.n, a.len, not a.no_ai)
            (job / "clips.json").write_text(json.dumps(clips, indent=2, ensure_ascii=False), encoding="utf-8")
            made += _ship(job, dest, do_cut)
        else:
            log(f"Most-replayed moments: " + ", ".join(fmt_ts(w[0]) for w in wins))
            for k, (s0, e0, sc) in enumerate(wins, 1):
                log(f"--- moment {k}/{len(wins)} around {fmt_ts(s0)} (replay score {sc:.2f})")
                try:
                    job = get_source(a.source, (s0, e0))
                    transcribe(job, a.model, a.lang)
                    clips = _pick_clips(job, 1, a.len, not a.no_ai)
                    (job / "clips.json").write_text(json.dumps(clips, indent=2, ensure_ascii=False), encoding="utf-8")
                    made += _ship(job, dest, do_cut)
                except Exception as e:
                    log(f"Moment {k} failed: {str(e)[:150]}")
    log(f"Done! {made} clip(s) in {dest}")
    if os.name == "nt" and made:
        os.startfile(dest)


# ----------------------------------------------------------------- streamer mode (Twitch top clips)
STREAMERS_CFG = ROOT / "data" / "streamers.json"
READY = ROOT / "ready"


def load_streamers():
    try:
        return json.loads(STREAMERS_CFG.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_streamers(cfg):
    STREAMERS_CFG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def channel_of(v):
    v = v.strip().strip("/")
    m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", v)
    return (m.group(1) if m else v.lstrip("@")).lower()


def top_clips(ch, rng="7d", limit=30):
    """Most-viewed Twitch clips of a channel (the community already picked the best moments)."""
    import yt_dlp
    rng = {"24h": "24hr", "1d": "24hr", "day": "24hr", "week": "7d", "month": "30d"}.get(rng, rng)
    if rng not in ("24hr", "7d", "30d", "all"):
        rng = "7d"
    url = f"https://www.twitch.tv/{ch}/clips?filter=clips&range={rng}"
    with ydl({"quiet": True, "extract_flat": True, "playlistend": limit}) as y:
        info = y.extract_info(url, download=False)
    out = []
    for e in info.get("entries") or []:
        if e and e.get("url"):
            out.append({"id": str(e.get("id")), "url": e["url"], "title": e.get("title") or "",
                        "views": e.get("view_count") or 0, "dur": e.get("duration") or 0})
    return sorted(out, key=lambda c: -c["views"])     # #1 most watched first, then #2, #3 ...


def streamer_run(a, do_cut):
    import shutil
    chans = [channel_of(c) for c in re.split(r"[,\s]+", a.channels or "") if c.strip()]
    listf = Path(a.list) if getattr(a, "list", None) else ROOT / "data" / "streamers.txt"
    if not listf.is_absolute():
        listf = ROOT / listf
    group = listf.stem.replace("streamers_", "") if getattr(a, "list", None) else ""
    group = os.environ.get("CLIPPER_GROUP") or group     # campaign / general programs
    if not chans and listf.exists():
        chans = [channel_of(l.split("#")[0]) for l in listf.read_text(encoding="utf-8").splitlines()
                 if l.split("#")[0].strip()]
    if not chans:
        sys.exit("No streamer given. Type twitch names (e.g. lysium, kaicenat) or fill streamers.txt")
    cfg_all = load_streamers()
    os.environ["CLIPPER_NO_OPEN"] = "1"
    made = 0
    for ch in chans:
        cfg = cfg_all.get(ch, {})
        dest = (READY / group / ch) if group else (READY / ch)
        dest.mkdir(parents=True, exist_ok=True)
        done_f = dest / "done.txt"
        done = set()                                  # clips done for this streamer in ANY folder
        for df in list(READY.rglob(f"{ch}/done.txt")) + [done_f]:
            if df.exists():
                done |= set(df.read_text(encoding="utf-8").split())
        log(f"===== {ch}: looking at top clips ({a.range}) ...")
        try:
            min_views = int(os.environ.get("CLIPPER_MIN_VIEWS", "100"))   # 3-view clips are not "top" clips
            cands = [c for c in top_clips(ch, a.range, max(50, a.n * 4))     # deep list: #9, #10 ... too
                     if c["id"] not in done and c["dur"] >= 8 and c["views"] >= min_views]
        except Exception as e:
            log(f"Could not read {ch}'s clips: {str(e)[:120]}")
            continue
        if not cands:
            log(f"No new clips for {ch}.")
            continue
        for c in cands[:a.n]:
            log(f"--- [{ch}] {c['title']}  ({c['views']} views, {c['dur']:.0f}s)")
            try:
                job = get_source(c["url"])
                transcribe(job, a.model, a.lang)
                dur = probe_duration(job / "source.mp4") or c["dur"]
                title = c["title"].strip() or f"{ch} moment"
                clip = {"start": 0, "end": round(max(1.0, dur - 0.05), 2), "title": title,
                        "hook": title if a.hook else False,
                        "caption": cfg.get("caption", "{title} 😂 🎥 twitch.tv/{ch}").replace(
                            "{title}", title).replace("{ch}", ch),
                        "hashtags": cfg.get("hashtags", "#twitch #streamer #gaming #clips")}
                data = {"creator": f"twitch.tv/{ch}", "source_url": c["url"], "clips": [clip],
                        "no_links": bool(cfg.get("no_links"))}
                fc = cfg.get("facecam", "auto")
                if fc == "auto":
                    fc = detect_facecam(job / "source.mp4", pick=cfg.get("facecam_pick"))
                    log(f"Auto facecam: {fc or 'none found (blur layout)'}")
                ov = cfg.get("overlay", ch)
                if find_overlay(ov):
                    data["overlay"] = ov
                elif cfg.get("overlay"):
                    log(f"Overlay for {ch} not found (put it in overlays\\{ch}.png)")
                if fc and fc != "none":
                    data["facecam"] = fc
                (job / "clips.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                do_cut(job)
                for f in (job / "out").iterdir():
                    if f.suffix in (".mp4", ".txt"):
                        shutil.copy2(f, dest / f"{ch}_{f.name[3:] if f.name[:2].isdigit() else f.name}")
                with open(done_f, "a", encoding="utf-8") as fh:
                    fh.write(c["id"] + "\n")
                made += 1
            except Exception as e:
                log(f"FAILED: {str(e)[:150]}  (next clip)")
    log(f"Done! {made} streamer clip(s) ready in {READY}")
    if os.name == "nt" and made:
        os.startfile(READY)


def facecam_setup(ch, value=None):
    """Download one clip, show a grid, ask where the facecam is, save it for this streamer.
    'facecam darkviperau AUTO' saves the answer straight away, without the grid."""
    ch = channel_of(ch)
    if value:
        _save_facecam(ch, value.strip())
        return
    clips = top_clips(ch, "30d", 3)
    if not clips:
        sys.exit(f"No clips found for {ch}")
    job = get_source(clips[0]["url"])
    grid(job, at=min(5, max(1, clips[0]["dur"] / 2)))
    img = job / "grid.jpg"
    if os.name == "nt":
        os.startfile(img)
    print()
    print("grid.jpg khulse. Protiti box = 10%. Facecam (streamer er mukh) kothay?")
    print("  4 ta number likho: bam theke koto %, upor theke koto %, chowra koto %, uchu koto %")
    print("  Example: niche-bame choto facecam = 0,70,25,30")
    print("  AUTO = protiti clip e nije khuje nibe (je streamer layout bodlay)  |  NONE = facecam nai")
    _save_facecam(ch, input("Facecam: ").strip())


def _save_facecam(ch, v):
    cfg = load_streamers()
    cfg.setdefault(ch, {})
    if v.lower().startswith("a") or not v:
        cfg[ch]["facecam"] = "auto"
        log(f"{ch}: facecam will be found automatically in every clip.")
    elif v.lower().startswith("n"):
        cfg[ch]["facecam"] = "none"
        log(f"No facecam for {ch} (blur layout will be used).")
    elif parse_facecam(v):
        cfg[ch]["facecam"] = v
        log(f"Saved facecam for {ch}: {v}")
    else:
        log("Bujhlam na - AUTO set kore dilam.")
        cfg[ch]["facecam"] = "auto"
    save_streamers(cfg)


# ----------------------------------------------------------------- main
def as_num(v, default):
    try:
        x = float(str(v).strip())
        return x if x > 0 else default
    except Exception:
        return default


def as_time(v):
    """'1:30:00' / '90' -> seconds; anything else (typed words, empty) -> None."""
    if v is None or not re.fullmatch(r"\s*\d+(:\d+){0,2}(\.\d+)?\s*", str(v)):
        return None
    return parse_ts(str(v).strip())


def lenient_args(a):
    """People type 'pura video' instead of pressing Enter - treat junk as the default."""
    st = (getattr(a, "style", None) or "").strip().lower()
    if st and not getattr(a, "layout", None):
        if st.startswith("sp"):
            a.layout = "split"
        elif st.startswith("sh"):
            a.layout = "facecam" if a.facecam else "blur"
        elif not st.startswith("b"):
            sys.exit(f"Unknown style '{a.style}'. Type SPLIT, SHORT or BOTH.")
    if hasattr(a, "n"):
        a.n = int(as_num(a.n, 6))
        a.len = int(as_num(getattr(a, "len", 35), 35))
    if getattr(a, "creator", None) and (re.search(r"\bauto\b", a.creator, re.I) or a.creator.strip() == ""):
        a.creator = None


def main():
    ap = argparse.ArgumentParser(description="Free Auto-Clipper")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cut_args(p):
        p.add_argument("--style", default=None, help="SPLIT / SHORT / BOTH (any letter case)")
        p.add_argument("--layout", choices=["split", "blur", "crop", "facecam"], default=None,
                       help="split = clip on top + gameplay below (default when gameplay folder has videos)")
        p.add_argument("--gameplay", default=None, help="gameplay video or folder for split layout")
        p.add_argument("--captions", choices=["word", "line"], default=None, help="word = one big word at a time")
        p.add_argument("--color", default=None, help="caption colour, e.g. #4ADE35 (green) #FFE500 (yellow)")
        p.add_argument("--facecam", default=None, help="facecam area 'x,y,w,h' in percent, e.g. 0,65,25,35")
        p.add_argument("--creator", default=None, help="credit shown on the clip, e.g. @ChannelName")
        p.add_argument("--no-censor", action="store_true", help="keep swear words in captions/audio")
        p.add_argument("--no-endcard", action="store_true")
        p.add_argument("--gpu-encode", action="store_true", help="use NVENC to encode")

    def src_args(p):
        p.add_argument("--model", default="small", help="whisper model: base / small / medium")
        p.add_argument("--lang", default=None, help="e.g. en, bn (default: auto-detect)")
        p.add_argument("--from", dest="sfrom", default=None, help="download only from this time, e.g. 1:30:00")
        p.add_argument("--mins", default=None, help="how many minutes to download (with --from)")

    def auto_args(p):
        p.add_argument("-n", default="6", help="how many clips")
        p.add_argument("--len", default=str(_clip_len()), help="target clip length in seconds")
        p.add_argument("--no-ai", action="store_true", help="don't use a local AI even if one is running")
        cut_args(p)

    p = sub.add_parser("auto")
    p.add_argument("source", help="video link or local file path")
    src_args(p)
    auto_args(p)

    p = sub.add_parser("prepare")
    p.add_argument("source", help="video link or local file path")
    src_args(p)

    p = sub.add_parser("batch", help="process every link in a text file")
    p.add_argument("listfile", help="text file: one link per line, optional '| from | minutes'")
    p.add_argument("--model", default="small")
    p.add_argument("--lang", default=None)
    auto_args(p)

    p = sub.add_parser("viral", help="find the viral parts of a YouTube live stream or VOD")
    p.add_argument("source", help="YouTube link (live or finished)")
    src_args(p)
    p.add_argument("--repeat", default="1", help="live only: how many chunks to record one after another")
    auto_args(p)

    p = sub.add_parser("streamer", help="clip the most-viewed Twitch clips of streamers")
    p.add_argument("channels", nargs="?", default="", help="twitch names, e.g. 'lysium kaicenat' (empty = streamers.txt)")
    p.add_argument("--range", default="24hr", help="24hr | 7d | 30d | all")
    p.add_argument("--list", default=None, help="streamer list file, e.g. streamers_irl.txt")
    p.add_argument("--model", default="small")
    p.add_argument("--lang", default=None)
    p.add_argument("-n", default="5", help="clips per streamer")
    p.add_argument("--no-hook", dest="hook", action="store_false", help="don't put the clip title on screen")
    cut_args(p)

    p = sub.add_parser("facecam", help="set where a streamer's facecam is (one time per streamer)")
    p.add_argument("channel")
    p.add_argument("value", nargs="?", default=None, help="AUTO / NONE / x,y,w,h  (skip the grid)")

    p = sub.add_parser("cut")
    p.add_argument("job", help="job folder, e.g. jobs/My_Video")
    cut_args(p)

    p = sub.add_parser("grid")
    p.add_argument("job")
    p.add_argument("--at", type=float, default=60, help="second of the video to grab")

    a = ap.parse_args()
    need("ffmpeg")
    lenient_args(a)

    def do_cut(job):
        cut(job, a.gpu_encode, a.layout, a.creator, not a.no_censor, a.facecam, not a.no_endcard,
            a.captions, a.color, a.gameplay)

    def run_auto(source, section):
        job = get_source(source, section)
        transcribe(job, a.model, a.lang)
        log("Finding the best moments ...")
        clips = None if a.no_ai else llm_highlights(job, a.n, a.len)
        if not clips:
            clips = find_highlights(job, a.n, a.len)
            for c in clips:
                c["hook"] = False  # built-in titles are just transcript lines, not real hooks
        (job / "clips.json").write_text(json.dumps(clips, indent=2, ensure_ascii=False), encoding="utf-8")
        do_cut(job)

    def section_of(sfrom, mins):
        sfrom, mins = as_time(sfrom), as_num(mins, None)
        if sfrom is None and not mins:
            return None
        st = sfrom or 0.0
        return (st, st + 60 * (mins or 60))

    if a.cmd == "cut":
        do_cut(find_job(a.job))
        return
    if a.cmd == "facecam":
        facecam_setup(a.channel, a.value)
        return
    if a.cmd == "viral":
        a.repeat = int(as_num(a.repeat, 1))
        a.mins = as_num(a.mins, None)
        viral_run(a, do_cut)
        return
    if a.cmd == "streamer":
        if (a.style or "").strip().lower().startswith("sh"):
            a.layout = None  # facecam layout if this streamer has one saved, else blur
            os.environ["CLIPPER_SHORT_ONLY"] = "1"
        streamer_run(a, do_cut)
        return
    if a.cmd == "grid":
        grid(find_job(a.job), a.at)
        return
    if a.cmd == "batch":
        os.environ["CLIPPER_NO_OPEN"] = "1"
        lines = [l.strip() for l in Path(a.listfile).read_text(encoding="utf-8").splitlines()]
        lines = [l for l in lines if l and not l.startswith("#")]
        log(f"Batch: {len(lines)} video(s)")
        for k, line in enumerate(lines, 1):
            parts = [x.strip() for x in line.split("|")]
            log(f"===== [{k}/{len(lines)}] {parts[0]}")
            try:
                run_auto(parts[0], section_of(parts[1] if len(parts) > 1 and parts[1] else None,
                                              parts[2] if len(parts) > 2 and parts[2] else None))
            except Exception as e:
                log(f"FAILED: {e}  (moving on to the next one)")
        log("Batch finished. Clips are in each jobs\\<name>\\out folder.")
        if os.name == "nt":
            os.startfile(JOBS)
        return

    if os.path.isdir(a.source):
        sys.exit(f"'{a.source}' is a folder. Give a video LINK (or one video file) to clip, "
                 "not the gameplay folder - gameplay is used automatically.")
    section = section_of(a.sfrom, a.mins)
    if a.cmd == "prepare":
        job = get_source(a.source, section)
        transcribe(job, a.model, a.lang)
        log("Ready for Claude. Tell Claude the job folder name:")
        log(f"   {job.name}")
        return
    run_auto(a.source, section)


if __name__ == "__main__":
    main()
