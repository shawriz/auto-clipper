"""
HIT PICKER - ready\\ er clip gulo theke shudhu "hit" gulo rakhe, baki gulo rejected\\ e sorai.

Crash na khawar jonno 2 dhape kaj kore (GPU te ek shathe ekta):
  1) Whisper: protita clip er kotha lekha banay (GPU), tarpor Whisper ke GPU theke namay dey.
  2) Local AI (LM Studio, port 1234): protita clip ke 1-10 number dey, valo title likhe dey.
Night ba vod_clips cholar somoy eta chalabe na (nije check kore).

Ja rakhe: score 7+ (campaign streamer hole 6+), streamer proti max 2 ta (campaign hole 3), mot max 15.
Ja kore na: kichu MUCHE na (rejected\\ e sorai), to_post / campaign VOD / flipmaster / nilo chhoy na.

Usage: python hits.py            (normal)
       python hits.py --dry      (shudhu dekhabe, kichu sorabe na)
"""
import gc
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import clipper as C  # noqa: E402
import gpu           # noqa: E402

MIN_SCORE, MIN_SCORE_CAMPAIGN = 5, 4      # floor; best ones are taken first
PER_STREAMER, PER_STREAMER_CAMPAIGN = 2, 3
MAX_TOTAL = 15

PROMPT = """You judge short vertical clips (YouTube Shorts / TikTok) cut from a livestream of "{who}".
In the title use ONLY this person's name (or "bro" / "he"). NEVER write the name of any other streamer.
Below is everything said in one {dur:.0f}-second clip.

Score it 1-10 for how likely it is to go viral ON ITS OWN for a stranger scrolling:
10 = a clear funny/shocking/emotional moment with a payoff anyone gets.
7 = good, has a moment, makes sense without context.
4 = ordinary talk, needs context, no payoff.
1 = boring, mumbling, silence, menu/loading, or nothing happens.
Be strict: most stream moments are 3-5.
If the first 2-3 seconds are setup / small talk before anything happens, lower the score by 2
(people swipe away before the payoff).

"safe" = false if YouTube could age-restrict it: sexual talk or jokes, nudity talk, slurs or hateful talk,
drugs, graphic violence or gore, self-harm, or the clip is mostly swearing. Otherwise true.

Reply with ONLY JSON, no other text:
{{"score": <1-10>, "safe": <true/false>, "title": "<title like a real viewer would write it: 2-7 words, mostly lowercase, casual slang ok (e.g. \"bro really did that\", \"POV: chat finds out\", \"bro was NOT ready\"), say WHO + WHAT happened, no emoji, no hashtags, not clickbait words like Epic/Chaos/Moment>", "why": "<max 12 words>"}}

CLIP TRANSCRIPT:
{text}
"""


RISKY = re.compile(r"\b(lap ?dances?|strip|strippers?|twerk\w*|sexy|sex\w*|porn\w*|nudes?|naked|boob\w*|tits?|titties|dick\w*|cock|pussy|cum|horny|"
                   r"onlyfans|strip ?club|stripper|cocaine|coke|weed|meth|high af|n[i1]gg\w*|retard\w*|fag\w*|"
                   r"rape\w*|kill myself|suicide|consent)\b", re.I)


def log(m):
    print(f"[hits] {m}", flush=True)


def others_running():
    """True if night.py or vod_clips.py is running (then Whisper is busy -> don't load the AI too)."""
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_Process -Filter \"name like 'python%'\" | "
                              "Select-Object -ExpandProperty CommandLine"],
                             capture_output=True, text=True, timeout=30).stdout.lower()
        return "night.py" in out or "make_clips.py" in out
    except Exception:
        return False


def read_lines(txt):
    return txt.read_text(encoding="utf-8", errors="ignore").splitlines() if txt.exists() else []


def get(lines, key):
    return next((l.split(":", 1)[1].strip() for l in lines if l.startswith(key + ":")), "")


def txt_of(mp4):
    stem = re.sub(r"_(SHORT|SPLIT)$", "", mp4.stem)
    return mp4.with_name(stem + ".txt")


def candidates(scope="all"):
    cfg = json.loads((ROOT / "data" / "kit_config.json").read_text(encoding="utf-8"))
    skip = set(cfg.get("hold", [])) | {"_work"}
    vj = ROOT / "data" / "vod_jobs.json"
    if vj.exists():                       # fixed campaign VODs: keep all, don't judge
        skip |= {j["name"] for j in json.loads(vj.read_text(encoding="utf-8"))}
    planned = set()
    pj = ROOT / "to_post" / "planned.json"
    if pj.exists():
        planned = set(json.loads(pj.read_text(encoding="utf-8")))
    out = []
    base = ROOT / "ready" / scope if scope in ("campaign", "general") else ROOT / "ready"
    if not base.exists():
        return []
    for p in sorted(base.rglob("*.mp4")):
        if scope == "all" and {"campaign", "general"} & set(p.relative_to(ROOT / "ready").parts[:1]):
            continue                       # those two programs judge their own clips
        if skip & set(p.parts) or str(p) in planned:
            continue
        if get(read_lines(txt_of(p)), "HIT"):
            continue                       # already judged
        out.append(p)
    return out


def all_ready(scope="all"):
    base = ROOT / "ready" / scope if scope in ("campaign", "general") else ROOT / "ready"
    if not base.exists():
        return []
    planned = set()
    pj = ROOT / "to_post" / "planned.json"
    if pj.exists():
        planned = set(json.loads(pj.read_text(encoding="utf-8")))
    return [p for p in sorted(base.rglob("*.mp4")) if "_work" not in p.parts and str(p) not in planned]


def campaign_folders():
    try:
        cc = json.loads((ROOT / "data" / "cr_config.json").read_text(encoding="utf-8"))
        return {f.lower() for c in cc["campaigns"].values() for f in c.get("folders", [])}
    except Exception:
        return set()


def set_line(txt, key, value):
    lines = [l for l in read_lines(txt) if not l.startswith(key + ":")]
    lines.append(f"{key}: {value}")
    txt.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- phase 1: Whisper
def mute_pass(clips, dry):
    """Clips with bad / risky words: mute just those words in the audio (beep-out style silence) and
    star them in title + caption. The clip stays (audience likes them); nudity is still never allowed."""
    todo = []
    for p in clips:
        lines = read_lines(txt_of(p))
        if get(lines, "MUTED"):
            continue
        if RISKY.search(get(lines, "TITLE") + " " + get(lines, "SAID")) or C.BAD_WORDS.search(get(lines, "SAID")):
            todo.append(p)
    if not todo or dry:
        if todo:
            log(f"(--dry) {len(todo)} ta clip e kharap shobdo ache - asol run e mute hobe.")
        return
    log(f"{len(todo)} ta clip e kharap shobdo ache -> oi shobdo gula mute kore rakhchi ...")
    C.add_cuda_dll_dirs()
    pat = re.compile(RISKY.pattern + "|" + C.BAD_WORDS.pattern, re.I)
    with gpu.turn("whisper"):
        from faster_whisper import WhisperModel
        model = None
        for dev, comp in (("cuda", "int8_float32"), ("cpu", "int8")):
            try:
                model = WhisperModel("small", device=dev, compute_type=comp)
                break
            except Exception:
                continue
        tmp = Path(tempfile.gettempdir()) / "hits_mute.wav"
        for p in todo:
            try:
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(p), "-vn", "-ac", "1",
                                "-ar", "16000", str(tmp)], check=True)
                segs, _ = model.transcribe(C.load_wav(tmp), vad_filter=True, word_timestamps=True, language=clip_lang())
                spans = [(max(0, w.start - 0.08), w.end + 0.08) for sg in segs for w in (sg.words or [])
                         if pat.search(w.word.strip(" .,!?'\""))]
                if spans:
                    vol = ",".join(f"volume=enable='between(t,{a:.2f},{b:.2f})':volume=0" for a, b in spans)
                    out = p.with_name(p.stem + "_m.mp4")
                    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(p), "-c:v", "copy",
                                    "-af", vol, "-c:a", "aac", "-b:a", "160k", str(out)], check=True)
                    os.replace(out, p)
                txt = txt_of(p)
                lines = [(f"{l.split(':', 1)[0]}: {C.censor_text(l.split(':', 1)[1].strip())}"
                          if l.startswith(("TITLE:", "CAPTION:", "SAID:")) else l) for l in read_lines(txt)]
                lines = [RISKY.sub(lambda m: m.group(0)[0] + "*" * (len(m.group(0)) - 1), l)
                         if l.startswith(("TITLE:", "CAPTION:", "SAID:")) else l for l in lines]
                txt.write_text("\n".join(lines), encoding="utf-8")
                set_line(txt, "MUTED", f"{len(spans)} words")
                log(f"  mute: {p.name[:50]}  ({len(spans)} ta shobdo)")
            except Exception as e:
                log(f"  {p.name[:50]}: mute hoy nai ({str(e)[:60]})")
        del model
    log("Mute shesh.")


def transcribe_all(clips):
    todo = [p for p in clips if not get(read_lines(txt_of(p)), "SAID")]
    if not todo:
        return
    log(f"Dhap 1/2: {len(todo)} ta clip er kotha lekha banacchi (Whisper) ...")
    C.add_cuda_dll_dirs()
    with gpu.turn("whisper"):
        _whisper(todo)


def _whisper(todo):
    from faster_whisper import WhisperModel
    model = None
    for dev, comp in (("cuda", "int8_float32"), ("cpu", "int8")):
        try:
            model = WhisperModel("small", device=dev, compute_type=comp)
            log(f"  Whisper on {dev.upper()}")
            break
        except Exception as e:
            log(f"  {dev} hocche na ({str(e)[:80]})")
    tmp = Path(tempfile.gettempdir()) / "hits_audio.wav"
    for i, p in enumerate(todo, 1):
        try:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(p), "-vn", "-ac", "1",
                            "-ar", "16000", str(tmp)], check=True)
            segs, _ = model.transcribe(C.load_wav(tmp), vad_filter=True, beam_size=5, language=clip_lang())
            said = " ".join(s.text.strip() for s in segs).strip() or "(no talking)"
        except Exception as e:
            log(f"  {p.name[:50]}: parlam na ({str(e)[:60]})")
            continue
        set_line(txt_of(p), "SAID", said[:1500])
        if i % 10 == 0:
            log(f"  {i}/{len(todo)} done")
    del model                                  # free the GPU before the AI loads
    gc.collect()
    log("  Whisper bondho, GPU khali.")


# ---------------------------------------------------------------- phase 2: AI score
def clip_lang():
    """Language for Whisper on the short clips (kit_config "clip_lang", default English; "auto" = guess)."""
    try:
        v = json.loads((ROOT / "data" / "kit_config.json").read_text(encoding="utf-8")).get("clip_lang", "en")
    except Exception:
        v = "en"
    return None if not v or v == "auto" else v


NAMES = {"kai": "kai", "cenat": "kai", "speed": "speed", "ishowspeed": "speed", "timmy": "timmy",
         "skiimasktimmy": "timmy", "boeshi": "boeshi", "darealboeshi": "boeshi", "foltyn": "foltyn",
         "xqc": "xqc", "jynxzi": "jynxzi", "caseoh": "caseoh", "sypher": "sypher", "kreek": "kreek",
         "dylan": "dylan", "lauren": "lauren"}


def wrong_name(title, p, lines):
    """True if the AI's new title names a streamer who is NOT in this clip (the 'kai got SNAKED' bug)."""
    allowed = " ".join([p.parent.name, get(lines, "CREDIT"), get(lines, "CAPTION"), get(lines, "TITLE")]).lower()
    ok = {v for k, v in NAMES.items() if k in allowed}
    for w in re.findall(r"[a-z]+", title.lower().replace("'s", "")):
        if w in NAMES and NAMES[w] not in ok:
            return True
    return False


def ask_ai(base, model, who, dur, text):
    import time
    last = None
    for wait in (0, 8, 20):                         # model still loading / busy -> wait and try again
        if wait:
            time.sleep(wait)
        try:
            r = C._http_json(base + "/chat/completions", {
                "model": model, "temperature": 0.2, "max_tokens": 400,
                "messages": [{"role": "user", "content": PROMPT.format(who=who, dur=dur, text=text[:1200])}]},
                timeout=300)
            break
        except Exception as e:
            last = e
    else:
        raise last
    t = r["choices"][0]["message"]["content"]
    t = re.sub(r"(?s)<think>.*?</think>", "", t)
    a, b = t.find("{"), t.rfind("}")
    d = json.loads(t[a:b + 1])
    sc = max(1.0, min(10.0, float(d.get("score", 1))))
    why = str(d.get("why", ""))[:100]
    # words / talk are fine (GTA content); only the PICTURE (nudity) is checked - see nsfw_pass
    return sc, str(d.get("title", ""))[:70], why


def unload(base, model):
    try:  # Ollama
        C._http_json(base.replace("/v1", "") + "/api/generate", {"model": model, "keep_alive": 0}, timeout=30)
    except Exception:
        pass
    gpu.lms_unload()                            # LM Studio


def pick_model(base, default):
    return default                              # clipper.find_llm already chose (kit_config "ai_model")


def main():
    """One hits.py at a time (clip line and upload line may both call it): the 2nd waits."""
    fh = open(ROOT / "data" / "hits.lock", "a+")
    gpu._os_lock(fh)
    try:
        _main()
    finally:
        gpu._os_unlock(fh)
        fh.close()


def _main():
    global MAX_TOTAL, PER_STREAMER, PER_STREAMER_CAMPAIGN
    pr = next((x.split("=", 1)[1] for x in sys.argv if x.startswith("--per=")), "")
    if pr.isdigit():                               # --per=N: at most N per creator (campaign program)
        PER_STREAMER = PER_STREAMER_CAMPAIGN = int(pr)
    dry = "--dry" in sys.argv
    scope = next((x.split("=", 1)[1] for x in sys.argv if x.startswith("--scope=")), "all")
    mx = next((x.split("=", 1)[1] for x in sys.argv if x.startswith("--max=")), "")
    if mx.isdigit():
        MAX_TOTAL = int(mx)
    llm = C.find_llm()
    every = all_ready(scope)                        # incl. campaign VOD clips (AI doesn't judge those)
    only = next((x.split("=", 1)[1].lower() for x in sys.argv if x.startswith("--only=")), "")
    if only:                                        # e.g. --only=ranking: just those files
        every = [p for p in every if only in p.name.lower()]
    if every:
        nsfw_pass(every, dry)                       # ALWAYS: naked body / sex scene -> never posted
    clips = [p for p in candidates(scope) if p.exists() and (not only or only in p.name.lower())]
    if not llm:
        log("Local AI pacchi na -> AI number dilam na (nudity check hoye geche).")
        log("LM Studio khulun -> Developer tab -> server 'Running' (port 1234) kina dekhun.")
        for p in clips:
            if not dry:
                set_line(txt_of(p), "HIT", "noai")
        return
    if not clips:
        log("Notun clip nai, kichu korar nai.")
        return
    log(f"{len(clips)} ta notun clip judge korbo.")
    transcribe_all(clips)
    mute_pass(clips, dry)

    base, model = llm
    model = pick_model(base, model)
    log(f"Dhap 2/2: AI ({model}) number dicche ...")
    scored = []
    with gpu.turn("ai"):
        _score(clips, base, model, scored)
    finish(scored, dry)


def _score(clips, base, model, scored):
    for i, p in enumerate(clips, 1):
        lines = read_lines(txt_of(p))
        said = get(lines, "SAID")
        who = p.parent.name
        dur = C.probe_duration(p) or 35
        cached = get(lines, "AISCORE")              # judged before (e.g. by a --dry run)
        if get(lines, "REVIEWED"):                  # watched + picked by a person / Claude: keep, keep its title
            s, title, why = 10.0, "", "REVIEWED - picked by watching (AI reads text only)"
        elif cached and cached.count("|") >= 2 and "AI error" not in cached:   # failed before -> ask again
            a, b, c = cached.split("|", 2)
            s, title, why = float(a), b, c
        elif not said or said == "(no talking)" or len(said.split()) < 6:
            s, title, why = 2.0, "", "almost no talking"
        else:
            try:
                s, title, why = ask_ai(base, model, who, dur, said)
            except Exception as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", "ignore")[:150]        # LM Studio says why
                except Exception:
                    pass
                log(f"  {p.name[:45]}: AI error ({str(e)[:50]} {body}) - majhari number (4) dilam")
                s, title, why = 4.0, "", "AI error - no score"
            set_line(txt_of(p), "AISCORE", f"{s:.0f}|{title.replace('|', '/')}|{why.replace('|', '/')}")
        ai = s
        if why.startswith("UNSAFE"):
            pass                                    # no bonus for risky clips
        elif "/clip/" in get(lines, "FULL VIDEO") or "twitch.tv/" in get(lines, "FULL VIDEO") and "/clip" in str(p).lower():
            # Twitch top clip: viewers already liked it. Bonus, but a real AI 7-8 still comes first.
            start = 5.0 if why == "almost no talking" else s    # visual moment: AI can't read it
            s = min(8.0, start + 2)                  # (was named 'base' = overwrote the AI url -> AI errors)
            why = f"Twitch top clip +2 (AI {ai:.0f}: {why})"[:100]
        scored.append((s, p, title, why, ai))
        if i % 10 == 0:
            log(f"  {i}/{len(clips)} done")


def nsfw_pass(clips, dry):
    """Look at the PICTURE (1 frame per second, NudeNet, CPU): nudity / sex scenes are rejected
    whatever the transcript or AI says. GTA VI strip clubs, streamer content etc."""
    try:
        import nsfw_check
    except Exception as e:
        log(f"NSFW checker load hoy nai ({str(e)[:60]}) - 'python -m pip install nudenet' lagbe. "
            "Nirapottar jonno AJ KONO clip post hobe na.")
        sys.exit(1)
    todo = [p for p in clips if not get(read_lines(txt_of(p)), "NSFW")]
    if todo:
        log(f"Nudity check (chobi dekhe): {len(todo)} ta clip ...")
    bad = 0
    for i, p in enumerate(clips, 1):
        txt = txt_of(p)
        res = get(read_lines(txt), "NSFW")
        if not res:
            try:
                if dry:
                    is_bad, worst, hits_, label = nsfw_check.check(p)
                    res = f"{'BAD' if is_bad else 'ok'} {worst:.2f} {hits_} {label}"
                else:                                # nudity -> blur that part; too much -> drop
                    what, worst, label = nsfw_check.blur_nudity(p)
                    res = {"clean": "ok 0.00", "blurred": f"ok blurred {worst:.2f} {label}",
                           "drop": f"BAD {worst:.2f} {label}"}[what]
                    if what == "blurred":
                        log(f"  BLUR: {p.parent.name}/{p.name[:45]} - nagno ongsho jhapsha kore dilam")
            except Exception as e:
                log(f"  {p.name[:50]}: check hoy nai ({str(e)[:50]}) - safe na dhore bad dilam")
                res = "BAD check failed"
            if not dry:
                set_line(txt, "NSFW", res)
        if res.startswith("BAD"):
            bad += 1
            log(f"  NSFW -> baad: {p.parent.name}/{p.name[:50]}  ({res})")
            if not dry:
                dest = ROOT / "rejected" / "nsfw"
                dest.mkdir(parents=True, exist_ok=True)
                for f in [p, txt]:
                    if f.exists():
                        shutil.move(str(f), str(dest / f.name))
        if i % 20 == 0:
            log(f"  {i}/{len(clips)} checked")
    log(f"Nudity check shesh: {bad} ta baad.")


def finish(scored, dry):
    camp = campaign_folders()
    scored.sort(key=lambda x: (-x[0], -x[4]))             # tie -> higher real AI score first
    scored = [x[:4] for x in scored]
    keep, per = [], {}
    for s, p, title, why in scored:
        who = p.parent.name.lower()
        is_c = who in camp
        if s < (MIN_SCORE_CAMPAIGN if is_c else MIN_SCORE):
            continue
        if per.get(who, 0) >= (PER_STREAMER_CAMPAIGN if is_c else PER_STREAMER) or len(keep) >= MAX_TOTAL:
            continue
        per[who] = per.get(who, 0) + 1
        keep.append(p)

    print()
    log(f"===== HIT: {len(keep)} ta rakhlam, {len(scored) - len(keep)} ta rejected\\ e =====")
    for s, p, title, why in scored:
        mark = "KEEP" if p in keep else "    "
        print(f"  {mark} {s:4.1f}  {p.parent.name[:14]:14} {(title or p.stem)[:45]:45} | {why}")
    if dry:
        log("--dry: kichu sorai nai.")
        return

    for s, p, title, why in scored:
        txt = txt_of(p)
        if p in keep:
            lines = read_lines(txt)
            old = get(lines, "TITLE")
            if title and wrong_name(title, p, lines):
                log(f"  title '{title}' names someone not in the clip - purono title rakhlam: '{old}'")
                title = ""
            if title:
                new = C.censor_text(title)
                lines = [f"TITLE: {new}" if l.startswith("TITLE:") else
                         (l.replace(old, new) if l.startswith("CAPTION:") and old else l) for l in lines]
                txt.write_text("\n".join(lines), encoding="utf-8")
            set_line(txt, "HIT", f"{s:.0f}")
        else:
            dest = ROOT / "rejected" / p.parent.name
            dest.mkdir(parents=True, exist_ok=True)
            set_line(txt, "HIT", f"{s:.0f} rejected")
            for f in [p, txt] + list(p.parent.glob(re.sub(r"_(SHORT|SPLIT)$", "", p.stem) + "_*.mp4")):
                if f.exists():
                    shutil.move(str(f), str(dest / f.name))
    log("Shesh! Ekhon morning.bat / post_now.bat shudhu hit gulo post korbe.")


if __name__ == "__main__":
    main()
