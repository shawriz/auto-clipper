"""
RANKING video maker - "Ranking best <streamer> GTA VI moments" style Short (reach er jonno).
  * streamer er Twitch top clips (last 7 din) nay, nudity check kore (kharap gula baad)
  * kom view theke beshi view: #5 -> #1 (sobcheye beshi dekha clip = #1)
  * upore title, bame rang-berang 1. 2. 3. 4. 5., protita clip cholar somoy tar label (Twitch clip er nam)
  * output: ready\\general\\<streamer>\\ranking_....mp4 + .txt  (GENERAL / post_now er sathe post hoy)

Usage: python ranking.py <twitch nam> [-n 5] [--game "GTA VI"] [--range 7d]
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import clipper as C  # noqa: E402

W, H = 1080, 1920
TOP = 300                     # black title bar
VID_H = 1350                  # 4:5 video area
COLORS = ["#FFE500", "#34D399", "#EF4444", "#38BDF8", "#A855F7", "#F97316", "#EC4899"]
FONTS = ["C:/Windows/Fonts/ariblk.ttf", "C:/Windows/Fonts/arialbd.ttf",
         "/usr/share/fonts/truetype/google-fonts/Poppins-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def log(m):
    print(f"[ranking] {m}", flush=True)


def font():
    f = next((x for x in FONTS if Path(x).exists()), FONTS[-1])
    return f.replace(":", "\\:")          # ffmpeg filter needs C\:/...


def plain(t, n=34):
    """Label text: no emoji (font can't draw them), no swear words, short."""
    t = C.censor_text(C.clean_text(t))
    t = re.sub(r"[^\w\s'!?.,&()#-]", "", t).strip()
    return (t[:n - 1] + "…") if len(t) > n else (t or "this moment")


def segment(src, out, dur, n, k, labels, title_parts, credit, work):
    """One part of the video: clip k (rank number k) playing, labels of shown ranks filled in."""
    fnt = font()
    files = []

    def tf(name, text):                   # text in a file -> no escaping trouble
        p = work / name
        p.write_text(text, encoding="utf-8")
        files.append(p)
        return name

    f = ["[0:v]crop='min(iw,ih*4/5)':'min(ih,iw*5/4)',"f"scale={W}:{VID_H},setsar=1[v]",
         f"color=c=black:s={W}x{H}:d={dur:.2f}[bg]",
         f"[bg][v]overlay=0:{TOP}[c]"]
    last = "c"
    y = 70
    for i, (txt, col) in enumerate(title_parts):           # title: 2 lines, coloured words
        fs = max(40, min(68, int(1700 / max(1, len(txt)))))  # long title -> smaller letters, stays on screen
        f.append(f"[{last}]drawtext=fontfile='{fnt}':textfile={tf(f't{k}_{i}.txt', txt)}:fontcolor={col}:"
                 f"fontsize={fs}:x=(w-text_w)/2:y={y + i * 95}:borderw=3:bordercolor=black[t{i}]")
        last = f"t{i}"
    for r in range(1, n + 1):                               # 1. 2. 3. ... on the left
        ry = TOP + 70 + (r - 1) * 150
        col = COLORS[(r - 1) % len(COLORS)]
        f.append(f"[{last}]drawtext=fontfile='{fnt}':text='{r}.':fontcolor={col}:fontsize=96:"
                 f"x=40:y={ry}:borderw=6:bordercolor=black[r{r}]")
        last = f"r{r}"
        if r in labels:                                     # already shown (or now playing) -> label
            box = "white@0.95" if r == k else "white@0.75"
            f.append(f"[{last}]drawtext=fontfile='{fnt}':textfile={tf(f'l{k}_{r}.txt', labels[r])}:"
                     f"fontcolor=black:fontsize=46:x=170:y={ry + 22}:box=1:boxcolor={box}:boxborderw=14[l{r}]")
            last = f"l{r}"
    f.append(f"[{last}]drawtext=fontfile='{fnt}':textfile={tf(f'c{k}.txt', credit)}:fontcolor=white:"
             f"fontsize=40:x=(w-text_w)/2:y={TOP + VID_H + 60}:borderw=2:bordercolor=black[out]")
    cmd = ["ffmpeg", "-y", "-v", "error", "-t", f"{dur:.2f}", "-i", str(src),
           "-filter_complex", ";".join(f), "-map", "[out]", "-map", "0:a?",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
           "-r", "30", "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "160k", "-t", f"{dur:.2f}", out.name]
    subprocess.run(cmd, cwd=work, check=True)


def yt_top(handle, limit=40):
    """Most-viewed recent Shorts of a YouTube channel (works for streamers who are on YouTube, e.g. IShowSpeed)."""
    handle = handle if handle.startswith("@") else "@" + handle
    with C.ydl({"quiet": True, "extract_flat": True, "playlistend": limit}) as y:
        info = y.extract_info(f"https://www.youtube.com/{handle}/shorts", download=False)
    out = []
    for e in info.get("entries") or []:
        if e and e.get("id"):
            out.append({"id": e["id"], "url": f"https://www.youtube.com/shorts/{e['id']}",
                        "title": e.get("title") or "", "views": e.get("view_count") or 0,
                        "dur": e.get("duration") or 30, "credit": f"youtube.com/{handle}"})
    return out


def sources(arg):
    """'xqc' = Twitch, '@IShowSpeed' or a youtube link = YouTube, 'kaicenat|@KaiCenat' = both (cross)."""
    tw, yt = [], []
    for part in re.split(r"[|]", arg):
        p = part.strip()
        if not p:
            continue
        m = re.search(r"youtube\.com/(@[\w.-]+)", p)
        if m or p.startswith("@"):
            yt.append(m.group(1) if m else p)
        else:
            tw.append(C.channel_of(p))
    return tw, yt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("streamer")
    ap.add_argument("-n", default="5")
    ap.add_argument("--game", default="GTA VI")
    ap.add_argument("--range", default="7d")
    ap.add_argument("--max-sec", default="13", help="max seconds per moment")
    ap.add_argument("--title", default="", help='e.g. "Ranking all Mandy scenes" (one-video mode)')
    a = ap.parse_args()
    n = max(3, min(7, int(C.as_num(a.n, 5))))
    max_sec = C.as_num(a.max_sec, 13)
    import nsfw_check
    if re.search(r"youtube\.com/watch|youtu\.be/|twitch\.tv/videos/", a.streamer):   # ONE video -> rank its scenes
        picked, ch, title_parts = video_scenes(a, n, max_sec, nsfw_check)
        return render(a, picked, ch, title_parts, max_sec)
    tw, yt = sources(a.streamer)
    ch = (tw[0] if tw else yt[0].lstrip("@")).lower()

    lists = []
    for t in tw:
        log(f"Twitch {t}: top clips ({a.range}) khujchi ...")
        try:
            cl = [dict(c, credit=f"twitch.tv/{t}") for c in C.top_clips(t, a.range, 25)
                  if c["dur"] >= 6 and c["views"] >= 100]
            lists.append(sorted(cl, key=lambda c: -c["views"]))
        except Exception as e:
            log(f"  Twitch hoy nai: {str(e)[:80]}")
    for h in yt:
        log(f"YouTube {h}: shobcheye beshi dekha Shorts khujchi ...")
        try:
            cl = [c for c in yt_top(h) if c["views"] >= 1000]
            game = [c for c in cl if a.game.split()[0].lower() in c["title"].lower()]
            cl = game                                        # ONLY clips about the game (Speed: KFC/challenges got in)
            if len(cl) < 3:
                log(f"  {h}: Shorts e {a.game} er clip {len(cl)} ta - skip.")
            lists.append(sorted(cl, key=lambda c: -c["views"]))
        except Exception as e:
            log(f"  YouTube hoy nai: {str(e)[:80]}")
    cands = []                                              # cross: take turns, best of each platform first
    while any(lists):
        for l in lists:
            if l:
                cands.append(l.pop(0))
    if len(cands) < 3:
        sys.exit(f"{ch} er jothesto top clip nai ({len(cands)} ta). Onno streamer dao ba --range 30d.")
    picked = []
    for c in cands:                                         # most viewed first
        if len(picked) >= n:
            break
        if C.BAD_WORDS.search(c["title"]) and len(C.BAD_WORDS.findall(c["title"])) > 1:
            continue
        try:
            job = C.get_source(c["url"])
        except Exception as e:
            log(f"  download hoy nai: {c['title'][:40]} ({str(e)[:60]})")
            continue
        bad, worst, hits, label = nsfw_check.check(job / "source.mp4")
        if bad:
            log(f"  NSFW -> baad: {c['title'][:40]} ({label} {worst:.2f})")
            continue
        if (C.probe_duration(job / "source.mp4") or 0) < 5:
            continue
        picked.append((c, job / "source.mp4"))
        log(f"  ok: {c['title'][:50]}  ({c['views']} views)")
    name = (C.load_streamers().get(ch, {}).get("display") or ch).replace("_", " ").strip()
    name = name[:1].upper() + name[1:]
    title_parts = [(f"Ranking best {name}", "white"), (f"{a.game} moments", "#FFE500")]
    render(a, picked, ch, title_parts, max_sec, name)


def video_scenes(a, n, max_sec, nsfw_check):
    """One long video (e.g. all Mandy cutscenes): each chapter = one scene; the most intense
    (loudest) part of each chapter; nudity-checked; ranked by intensity."""
    url = a.streamer.strip()
    with C.ydl({"quiet": True, "skip_download": True}) as y:
        info = y.extract_info(url, download=False)
    chap = [(c["start_time"], c["end_time"], c["title"]) for c in (info.get("chapters") or [])]
    job = C.get_source(url)
    src = job / "source.mp4"
    audio = job / "audio.wav"
    if not audio.exists():
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                        str(audio)], check=True)
    if not chap:                                            # no chapters: best talking/loud moments
        log("Chapter nai -> best moment khujchi (Whisper diye kotha lekha, lomba video hole kichu minute) ...")
        C.transcribe(job)
        segs = json.loads((job / "segments.json").read_text(encoding="utf-8"))
        hm = info.get("heatmap") or []
        vdur = float(info.get("duration") or (hm[-1]["end_time"] if hm else 0) or 0)
        # intro / end-screen get "replayed" a lot but are not moments -> skip both edges
        lo, hi = max(20.0, vdur * 0.04), vdur - max(30.0, vdur * 0.08)
        hm = [h for h in hm if h["start_time"] >= lo and h["end_time"] <= hi]
        if len(hm) >= 15:                                   # YouTube "Most replayed": viewers' own best parts
            log("  YouTube 'Most replayed' data ache -> oita diye bachchi")
            moments = []
            for h in sorted(hm, key=lambda h: -h.get("value", 0)):
                mid = (h["start_time"] + h["end_time"]) / 2
                st = max(0.0, mid - max_sec * 0.6)
                if all(abs(st - m["start"]) > max_sec * 2 for m in moments):
                    moments.append({"start": st, "end": st + max_sec, "replay": h.get("value", 0)})
                if len(moments) >= n + 3:
                    break
        else:
            moments = C.find_highlights(job, n + 3, int(max_sec))
        moments = [snap(m, segs, max_sec) for m in moments]     # cut on sentence edges, not mid-word
        texts = [" ".join(x["text"] for x in segs if x["e"] > m["start"] and x["s"] < m["end"]) for m in moments]
        keep = judge(texts)                                    # AI: drop pieces that make no sense alone
        moments = [m for m, k in zip(moments, keep) if k]
        texts = [t for t, k in zip(texts, keep) if k]
        labels = scene_labels(texts)
        chap = [(m["start"], m["end"], lab, m.get("replay"), True) for m, lab in zip(moments, labels)]
    log(f"Video: {info.get('title', '')[:70]}  ({len(chap)} ta scene/moment)")
    loud = C.loudness_per_second(job)
    seg_len = int(max_sec)
    found = []
    for i, (s0, e0, title, *extra) in enumerate(chap):
        fs, fe = float(s0), float(min(e0, len(loud)))       # exact sentence edges (snapped scenes)
        s0, e0 = int(s0), int(min(e0, len(loud)))
        if e0 - s0 < 6:
            continue
        if len(extra) > 1 and extra[1]:                     # already cut on sentence edges -> use as is
            L, at = round(fe - fs, 2), round(fs, 2)
            best = float(loud[s0:max(e0, s0 + 1)].mean())
        else:
            L = min(seg_len, e0 - s0)
            best, at = -1e9, s0
            for t in range(s0, e0 - L + 1):                 # loudest window inside the chapter
                v = float(loud[t:t + L].mean())
                if v > best:
                    best, at = v, t
        seg = job / f"scene_{i:02d}.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(at), "-t", str(L), "-i", str(src),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", str(seg)], check=True)
        bad, worst, hits, label = nsfw_check.check(seg)
        if bad:
            log(f"  NSFW -> baad: {title[:45]} ({label} {worst:.2f})")
            continue
        owner = info.get("channel") or info.get("uploader") or (info.get("uploader_id") or "").lstrip("@")
        score = extra[0] if extra and extra[0] is not None else best   # Most replayed beats loudness
        found.append(({"title": title.strip('"'), "views": score, "dur": L,
                       "credit": f"{owner} (YouTube)", "url": info.get("webpage_url") or url}, seg))
        log(f"  ok: {title[:50]}")
    found.sort(key=lambda x: -x[0]["views"])                # most intense = #1
    picked = found[:n]
    t = a.title or make_title(info.get("title", ""), [c["title"] for c, _ in found])
    log(f"Title: {t}")
    ch = slugify_name(t)
    title_parts = [(t, "white"), (a.game, "#FFE500")]
    return picked, ch, title_parts


def ai_text(prompt, fallback, max_tokens=60):
    """Ask LM Studio (if running) for a short text; GPU turn so Whisper never runs at the same time."""
    llm = C.find_llm()
    if not llm:
        return fallback
    base, model = llm
    try:
        import gpu
        with gpu.turn("ai"):
            r = C._http_json(base + "/chat/completions", {
                "model": model, "temperature": 0.7, "max_tokens": max_tokens,
                "messages": [{"role": "user", "content": prompt}]}, timeout=300)
        t = r["choices"][0]["message"]["content"]
        t = re.sub(r"(?s)<think>.*?</think>", "", t).strip().strip('"').splitlines()[0].strip().strip('"')
        return t[:70] or fallback
    except Exception as e:
        log(f"  AI kaj korlo na ({str(e)[:60]}) - nijer niyome dilam")
        return fallback


def make_title(video_title, labels):
    """Ranking-style title from the video's own title, e.g. 'GTA 6 Friendzoning Mandy' ->
    'Ranking every Mandy friendzone moment'."""
    clean = re.sub(r"(?i)\b(gta ?(6|vi|v)|grand theft auto( 6| vi)?|4k|60fps|no commentary|gameplay|"
                   r"cutscene|ps5( pro)?|pc|full|walkthrough|part \d+)\b", "", video_title)
    clean = re.sub(r"[|()\[\]:\-]+", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip() or "the best scenes"
    fallback = f"Ranking {clean}"
    prompt = (f"A YouTube video is called: \"{video_title}\". Its scenes are: {', '.join(labels[:8])}.\n"
              "Write ONE catchy title for a YouTube Short that RANKS these scenes from worst to best.\n"
              "Style examples: 'Ranking all Mandy scenes', 'Ranking every time Jason got friendzoned', "
              "'Ranking Lucia's best moments'.\nRules: start with 'Ranking', max 7 words, no emoji, "
              "no hashtags, do not mention GTA. Reply with ONLY the title.")
    t = ai_text(prompt, fallback)
    if not t.lower().startswith("ranking"):
        t = "Ranking " + t
    t = C.censor_text(C.clean_text(t))
    t = re.sub(r"[^\w\s'!?&-]", "", t).strip()
    words, out = t.split(), ""
    for w in words:                                 # max ~42 chars, cut between words
        if len(out) + len(w) + 1 > 42:
            break
        out = (out + " " + w).strip()
    return out or "Ranking the best scenes"


def snap(m, segs, max_sec):
    """Move start/end to where a spoken sentence begins/ends (max ~max_sec+5 s), so a scene is a whole bit."""
    st, en = m["start"], m["end"]
    inside = [x for x in segs if x["e"] > st and x["s"] < en]
    if inside:
        if st - inside[0]["s"] <= 4:
            st = inside[0]["s"]
        last = inside[-1]
        if last["e"] - en <= 5:
            en = last["e"]
        else:                                               # long last sentence -> end on the one before
            prev = [x for x in inside if x["e"] <= en]
            if prev and prev[-1]["e"] - st >= 6:
                en = prev[-1]["e"]
    en = min(en, st + max_sec + 5)
    return dict(m, start=max(0.0, st - 0.3), end=en + 0.4)


def judge(texts):
    """Ask the AI: does this piece make sense on its own and is it worth watching? -> keep list."""
    keep = []
    for t in texts:
        if not t or len(t.split()) < 6:                    # mostly visual / no talk: can't judge, keep
            keep.append(True)
            continue
        ans = ai_text("A ranking video shows short scenes cut from a longer video. Here is what is said in one "
                      f"cut scene:\n\"{t[:600]}\"\nDoes it make sense on its own (clear setup and payoff, "
                      "not cut in the middle of a thought) AND is it funny, shocking or hype? "
                      "Reply with ONLY a number 1-10.", "6", 5)
        try:
            sc = int(re.search(r"\d+", ans).group(0))
        except Exception:
            sc = 6
        log(f"  AI {sc}/10: {t[:60]}")
        keep.append(sc >= 4)
    if sum(keep) < 3:                                       # never throw almost everything away
        return [True] * len(texts)
    return keep


def scene_labels(texts):
    """Short label (3-6 words) for each moment from what is said in it."""
    out = []
    for t in texts:
        fb = plain(t, 34) if t else "this moment"
        if not t or len(t.split()) < 3:
            out.append(fb)
            continue
        out.append(plain(ai_text("Here is what is said in a short GTA 6 cutscene moment:\n"
                                 f"\"{t[:400]}\"\nWrite a funny 3-6 word label for it (like a meme caption). "
                                 "No emoji. Reply with ONLY the label.", fb, 30), 34))
    return out


def slugify_name(t):
    return re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_")[:30] or "video"


def render(a, picked, ch, title_parts, max_sec, name=None):
    if len(picked) < 3:
        sys.exit("Nirapod clip 3 tar kom - ranking banano gelo na.")
    n = len(picked)
    order = list(reversed(picked))                          # weakest shown first = rank n, best = #1 at the end

    stamp = datetime.now().strftime("%m%d_%H%M")
    work = C.JOBS / f"ranking_{ch}_{stamp}"
    work.mkdir(parents=True, exist_ok=True)
    labels, parts = {}, []
    for i, (c, src) in enumerate(order):
        rank = n - i
        labels[rank] = plain(c["title"])
        dur = min(max_sec + 6, (C.probe_duration(src) or c["dur"]) - 0.1)   # +6: whole sentence
        out = work / f"part_{i:02d}.mp4"
        log(f"#{rank}: {labels[rank]}  ({dur:.0f}s)")
        segment(src, out, dur, n, rank, dict(labels), title_parts, f"Credit: {c['credit']}", work)
        parts.append(out)
    (work / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    final = work / "ranking.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "list.txt",
                    "-c", "copy", "-movflags", "+faststart", final.name], cwd=work, check=True)

    dest = C.ROOT / "review" / f"ranking_{ch}"          # v2: checked before posting
    dest.mkdir(parents=True, exist_ok=True)
    base = f"{ch}_ranking_{stamp}"
    shutil.copy2(final, dest / f"{base}_SHORT.mp4")
    # big working files not needed anymore: the parts + the downloaded source videos
    shutil.rmtree(work, ignore_errors=True)
    for _, src in picked:
        if src.parent.parent == C.JOBS:
            shutil.rmtree(src.parent, ignore_errors=True)
    title = f"Ranking the BEST {name} {a.game} moments" if name else f"{title_parts[0][0]} | {a.game}"
    credits = " / ".join(sorted({c["credit"] for c, _ in picked}))
    full = next((c["url"] for c, _ in picked if c.get("url")), "")      # one-video mode: the exact video
    (dest / f"{base}.txt").write_text("\n".join([
        f"TITLE: {title}",
        f"CAPTION: {title} 😂🎮 Which one is #1? 👇 🎥 {credits}",
        f"CREDIT: {credits}",
        f"FULL VIDEO: {full or 'https://' + credits.split(' / ')[0]}",
        f"HASHTAGS: {'#' + ch + ' ' if name else ''}#gta6 #ranking #funny #shorts",
        "HIT: ranking",
    ]), encoding="utf-8")
    log(f"Shesh! {dest / (base + '_SHORT.mp4')}")
    log("Post hobe GENERAL / post_now er sathe (agee nudity check hobe).")


if __name__ == "__main__":
    main()
