"""
v2 CLIP MAKER  (app runs it; by hand: python engine\\make_clips.py campaign --per 2)
  campaign : every active creator in campaigns.json (limit-full campaigns skipped)
  general  : next streamers from the 'general' list (rotation), GTA 6 VODs only
Steps: find source + hot-spot window (sources.py) -> ALL downloads at once (download time overlaps) ->
       one by one (GPU): transcribe (English) -> AI picks per+1 moments -> cut (owner's facecam, overlay,
       no end card) -> nudity check -> logo (ClipUp) -> review\\<creator>\\
Nothing is posted here: Claude checks review\\ first ("review koro"), then the app posts the approved ones.
"""
import argparse
import json
import queue
import re
import shutil
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config       # noqa: E402
import sources      # noqa: E402

REVIEW = ROOT / "review"
NAMES = {"kai": "kai", "cenat": "kai", "speed": "speed", "ishowspeed": "speed", "timmy": "timmy",
         "boeshi": "boeshi", "foltyn": "foltyn", "xqc": "xqc", "jynxzi": "jynxzi", "caseoh": "caseoh",
         "sypher": "sypher", "kreek": "kreek", "dylan": "dylan", "lauren": "lauren"}


def log(m):
    print(f"[make] {m}", flush=True)


def fix_names(text, who_txt, short):
    """The small AI copies streamer names that are not in the clip ('kai got SNAKED' on Foltyn) -> 'bro'/owner."""
    ok = {v for k, v in NAMES.items() if k in who_txt.lower()}

    def rep(m):
        w = m.group(0)
        return w if NAMES.get(w.lower()) in ok else short
    return re.sub(r"\b(" + "|".join(NAMES) + r")\b", rep, text or "", flags=re.I)


def limited():
    f = ROOT / "data" / "cr_limits.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    return {k for k, v in d.items() if v.get("blocked")}


def general_creators():
    """Streamers from the general list, starting where the last run stopped (data/general_next.json)."""
    c = config.campaigns()
    lst = [x for x in c.get("general", []) if x.strip()]
    f = ROOT / "data" / "general_next.json"
    i = json.loads(f.read_text(encoding="utf-8")).get("i", 0) if f.exists() else 0
    out = []
    for k in range(len(lst)):
        name = lst[(i + k) % len(lst)]
        out.append({"key": name.lower(), "label": name, "campaign": "", "source": {"twitch": name},
                    "overlay": None, "logo": "clipup", "credit": f"twitch.tv/{name}",
                    "caption": "{title} 😂 🎥 twitch.tv/" + name, "hashtags": "#gta6 #twitch #gaming", "mode": "general"})
    return out, i, len(lst)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["campaign", "general"])
    ap.add_argument("--per", type=int, default=2, help="clips per creator (after review)")
    ap.add_argument("--only", default="", help="comma list of creator keys")
    a = ap.parse_args()
    kit, cr, st = config.build()
    s = config.settings()
    minutes = int(s.get("window_minutes", 20))
    import clipper as C

    if a.mode == "campaign":
        full = limited()
        todo = []
        for c in config.creators():
            if a.only and c["key"] not in a.only.split(","):
                continue
            if c.get("campaign") in full:
                log(f"{c['label']}: campaign e 'Clip limit reached' - bad.")
                continue
            todo.append(c)
        plans = []
        for c in todo:
            p = sources.plan(c, minutes)
            if p:
                plans.append((c, p))
    else:
        want = max(1, -(-int(s.get("general_per_round", 12)) // a.per))       # streamers needed
        plans, tried = [], 0
        cands, i0, total = general_creators()
        for c in cands:
            if len(plans) >= want:
                break
            tried += 1
            p = sources.plan(c, int(s.get("general_window_minutes", minutes)))
            if p:
                plans.append((c, p))
        (ROOT / "data" / "general_next.json").write_text(json.dumps({"i": (i0 + tried) % max(1, total)}),
                                                         encoding="utf-8")
    if not plans:
        log("Clip korar moto kichu nai.")
        return

    # 1) every download at the same time (max 3), 2) GPU work one by one as downloads finish
    ready_q = queue.Queue()
    sem = threading.Semaphore(3)

    def dl(c, p):
        with sem:
            try:
                log(f"download: {c['label']} ...")
                job = C.get_source(p["url"], (p["start"], p["start"] + p["mins"] * 60))
                ready_q.put((c, p, job))
            except Exception as e:
                log(f"{c['label']}: download FAILED ({str(e)[:100]})")
                ready_q.put((c, p, None))
    ts = [threading.Thread(target=dl, args=x, daemon=True) for x in plans]
    for t in ts:
        t.start()
    made_total = 0
    for _ in plans:
        c, p, job = ready_q.get()
        if job is None:
            continue
        try:
            made_total += process(C, c, p, job, a.per, st)
            sources.mark_done(f"{p['url']}@{p['start']}")
        except Exception as e:
            log(f"{c['label']}: FAILED ({str(e)[:160]})")
    (REVIEW / "_STATUS.txt").write_text(
        f"{made_total} ta notun clip review er jonno ready.\nClaude ke bolo: 'review koro'\n", encoding="utf-8")
    log(f"===== SHESH: {made_total} ta clip review\\ e. Claude ke bolo 'review koro'. =====")


def process(C, c, p, job, per, st):
    lang = config.settings().get("clip_lang", "en")
    C.transcribe(job, lang=None if lang == "auto" else lang)
    n = per + 1
    length = int(config.settings().get("clip_len", 16))
    clips = C.llm_highlights(job, n, length)
    if not clips:
        clips = C.find_highlights(job, n, length)
        for x in clips:
            x["hook"] = False
    short = (c.get("label") or c["key"]).split()[0].lower()
    who_txt = " ".join([c["key"], c.get("label", ""), c.get("credit", ""), c.get("caption", "")])
    for x in clips:
        for f in ("title", "hook"):
            if isinstance(x.get(f), str):
                x[f] = fix_names(x[f], who_txt, short)
        x["caption"] = c["caption"].replace("{title}", x.get("title", "").strip())
        x["hashtags"] = c["hashtags"]
    return deliver(C, c, p, job, clips)


def deliver(C, c, p, job, clips, face=None):
    """Cut the given moments (owner facecam / overlay / no end card) -> nudity check -> logo -> review\<key>\."""
    data = {"creator": c.get("credit", ""), "source_url": p["url"], "clips": clips, "endcard": False}
    ov = c.get("overlay")
    if ov and C.find_overlay(ov):
        data["overlay"] = ov
    elif ov:
        log(f"{c['label']}: overlay '{ov}' paoa jay nai (overlays\\{ov}.png rakho)")
    fc = face or c.get("facecam", "auto")
    if fc in ("left", "right", "biggest"):
        fc = C.detect_facecam(job / "source.mp4", pick=fc)
    elif fc == "auto":
        fc = C.detect_facecam(job / "source.mp4", pick=c.get("facecam_pick", "biggest"))
        log(f"{c['label']}: facecam {fc or 'nai (blur layout: full picture)'}")
        if not fc and c.get("need_facecam"):
            log(f"  !! {c['label']} er campaign e facecam lagbe - review e dekhe nite hobe")
    if fc and fc != "none":
        data["facecam"] = fc
    out = job / "out"
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
    (job / "clips.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    import os
    os.environ["CLIPPER_SHORT_ONLY"] = "1"
    C.cut(job, endcard=False)
    dest = REVIEW / c["key"]
    dest.mkdir(parents=True, exist_ok=True)
    tag = (re.sub(r"\D", "", str(p["start"]))[-5:] or "0") + p.get("tag", "")
    made = 0
    import nsfw_check
    for f in sorted(out.glob("*_SHORT.mp4")):
        base = f.name[:-len("_SHORT.mp4")]
        txt = out / f"{base}.txt"
        mp4 = dest / f"{c['key']}_{tag}_{f.name}"
        t2 = dest / f"{c['key']}_{tag}_{base}.txt"
        shutil.copy2(f, mp4)
        shutil.copy2(txt, t2)
        what, worst, label = nsfw_check.blur_nudity(mp4)
        res = {"clean": "ok 0.00", "blurred": f"ok blurred {worst:.2f} {label}", "drop": f"BAD {worst:.2f} {label}"}[what]
        lines = t2.read_text(encoding="utf-8").splitlines() + [f"NSFW: {res}", f"JOB: {job.name}",
                                                                 f"CREATOR: {c['key']}", f"MODE: {c.get('mode', 'campaign')}",
                                                                 f"WINDOW: {p['why']}"]
        t2.write_text("\n".join(lines), encoding="utf-8")
        if not res.startswith("ok"):
            bad = ROOT / "rejected" / "nsfw"
            bad.mkdir(parents=True, exist_ok=True)
            shutil.move(str(mp4), bad / mp4.name)
            shutil.move(str(t2), bad / t2.name)
            log(f"  NSFW -> rejected: {mp4.name}")
            continue
        logo = c.get("logo")
        if logo and (c.get("mode") != "general" or re.search(sources.GTA_TITLE, p["title"] + " " + p["game"], re.I)):
            import brand
            b = brand.cfg().get(logo)
            if b:
                brand.burn(mp4, b)
                brand.fix_txt(t2, logo, b)
            else:
                log(f"  logo '{logo}' file nai (overlays\\{logo}.png)")
        made += 1
    log(f"{c['label']}: {made} ta clip -> review\\{c['key']}\\")
    return made


if __name__ == "__main__":
    main()
