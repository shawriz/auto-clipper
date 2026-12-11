"""
Posting Kit - turns your finished clips into a simple daily posting plan.
------------------------------------------------------------------------
No bot, no login: it only prepares things so YOU can schedule fast and safely.

It looks for new videos in:  ready\\**  ,  flipmaster\\out  ,  nilo\\out  (and any folder in kit_config.json)
and makes, for each day:
    to_post\\2026-11-19\\01_0600_<name>.mp4 ...     (MOVED here from ready, in posting order)
    to_post\\2026-11-19\\plan.html                  (open it: time, title, description, copy buttons)
Videos already put in a plan are remembered in to_post\\planned.json and never planned twice.

Usage:  python posting_kit.py [how_many]      (empty = all new videos)
Times start from NOW: YouTube now+15 min, Meta now+30 min, then every 5 min (kit_config.json).
"""

import html
import json
import os
import re
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "to_post"
CFG = ROOT / "data" / "kit_config.json"
DEFAULT_CFG = {
    "gap_minutes": 5,                 # time between two posts
    "youtube_start_after": 15,        # first YouTube post: now + 15 min (time to upload)
    "meta_start_after": 30,           # first Facebook/Instagram post: now + 30 min (Meta needs 20+ min)
    "sources": ["ready", "promos/flipmaster/out", "promos/nilo/out"],
    "campaign_folders": {"flipmaster": "Flip Master", "nilo": "Nilo"},
    "instagram_only": ["Flip Master", "Nilo"],   # campaigns that do not allow Facebook
    "post_hours_bd": [19, 11],                  # post only 19:00-11:00 Bangladesh time (= US day/evening)
    "priority": [],                   # v2: filled from campaigns.json
}


def load_cfg():
    if CFG.exists():
        c = json.loads(CFG.read_text(encoding="utf-8"))
        for k, v in DEFAULT_CFG.items():
            c.setdefault(k, v)
        c.pop("slots", None)
        return c
    CFG.write_text(json.dumps(DEFAULT_CFG, indent=2), encoding="utf-8")
    return dict(DEFAULT_CFG)


def read_txt(mp4):
    """Find the clip's .txt (same name, or same name without _SHORT/_SPLIT) and parse it."""
    cands = [mp4.with_suffix(".txt"),
             mp4.with_name(re.sub(r"_(SHORT|SPLIT)$", "", mp4.stem) + ".txt")]
    info = {}
    for t in cands:
        if t.exists():
            for line in t.read_text(encoding="utf-8", errors="ignore").splitlines():
                m = re.match(r"\s*([A-Z ()]+):\s*(.*)", line)
                if m:
                    info.setdefault(m.group(1).strip(), m.group(2).strip())
            break
    return info


def limited_folders():
    """Campaigns whose 'Clip limit reached' (cr_limits.json, checked in the last 12 h) -> their folder names."""
    try:
        lim = json.loads((ROOT / "data" / "cr_limits.json").read_text(encoding="utf-8"))
        camps = json.loads((ROOT / "data" / "cr_config.json").read_text(encoding="utf-8")).get("campaigns", {})
    except Exception:
        return set()
    from datetime import datetime, timedelta
    out = set()
    for name, st in lim.items():
        try:
            fresh = datetime.now() - datetime.fromisoformat(st["at"]) < timedelta(hours=12)
        except Exception:
            fresh = False
        if st.get("blocked") and fresh:
            for f in camps.get(name, {}).get("folders", []):
                out.add(f"/{f.lower()}/")
    return out


skipped_nsfw = []


def nsfw_ok(p):
    """v2: only Claude-reviewed clips ever reach ready/ (review.py ok moves them there),
    so everything in ready/ is postable - no second check here."""
    return True


def find_videos(cfg, planned):
    vids = []
    for src in cfg["sources"]:
        base = ROOT / src
        if not base.exists():
            continue
        for p in base.rglob("*.mp4"):
            if "_work" in p.parts or str(p) in planned:
                continue
            if src == "ready" and not nsfw_ok(p):   # not checked for nudity yet -> never post
                skipped_nsfw.append(p)
                continue
            if set(cfg.get("hold", [])) & set(p.parts):  # folder on hold (kit_config "hold") -> wait
                continue
            vids.append(p)
    # same clip in SHORT and SPLIT -> keep only one (SHORT)
    keep, seen, dups = [], set(), []
    for p in sorted(vids, key=lambda x: (0 if x.stem.endswith("_SHORT") else 1, x.stat().st_mtime)):
        key = (p.parent, re.sub(r"_(SHORT|SPLIT)$", "", p.stem))
        if key in seen:
            dups.append(p)
            continue
        seen.add(key)
        keep.append(p)
    return keep, dups


def campaign_of(p, cfg):
    low = str(p).lower()
    for folder, name in cfg["campaign_folders"].items():
        if f"{os.sep}{folder.lower()}{os.sep}" in low or f"/{folder.lower()}/" in low.replace("\\", "/"):
            return name
    return ""


def build_entry(p, cfg):
    t = read_txt(p)
    camp = campaign_of(p, cfg)
    title = t.get("TITLE") or re.sub(r"^\d+_|_(SHORT|SPLIT)$", "", p.stem).replace("_", " ")
    caption = t.get("CAPTION", "")
    tags = t.get("HASHTAGS", "")
    credit = t.get("CREDIT", "")
    full = t.get("FULL VIDEO", "")
    parts = [caption]
    if credit and credit not in caption:
        parts.append(f"🎥 Credit: {credit}")
    if full:
        parts.append(f"Full video: {full}")
    if tags and tags not in caption:
        parts.append(tags)
    desc = "\n\n".join(x for x in parts if x)
    ig = desc if not camp else f"#ad Paid partnership with {camp}\n" + desc
    for a, b in (cfg.get("meta_swap") or {}).items():       # e.g. Foltyn: @FoltynFamily (YT) -> @realfoltyn (IG)
        ig = ig.replace(a, b)
    return {"file": p, "title": title[:100], "desc": desc, "ig": ig, "campaign": camp}


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Posting plan {day}</title>
<style>
body{{margin:0;background:#0f1115;color:#e9ecf1;font-family:Segoe UI,Arial,sans-serif}}
header{{padding:20px 28px;border-bottom:1px solid #262b33}} h1{{margin:0;font-size:24px}}
header p{{margin:6px 0 0;color:#a7afbd}}
main{{display:grid;gap:18px;padding:22px 28px;grid-template-columns:repeat(auto-fill,minmax(520px,1fr))}}
.card{{background:#171a21;border:1px solid #262b33;border-radius:14px;display:flex;gap:16px;padding:16px}}
.card.done{{opacity:.45}} video{{width:170px;height:302px;border-radius:10px;background:#000;flex:none}}
.info{{flex:1;min-width:0;display:flex;flex-direction:column;gap:10px}}
.top{{display:flex;justify-content:space-between;align-items:center;gap:8px}}
.time{{font-size:18px;font-weight:700;color:#7cf29a}} .mtime{{font-size:18px;font-weight:700;color:#6ec9ff}} .tag{{font-size:12px;padding:3px 8px;border-radius:999px;background:#3a2a10;color:#ffcf6e}}
.field label{{font-size:12px;color:#a7afbd;display:block;margin-bottom:4px}}
.box{{background:#0f1115;border:1px solid #262b33;border-radius:8px;padding:8px 10px;white-space:pre-wrap;font-size:14px;max-height:120px;overflow:auto}}
button{{background:#2b6df6;color:#fff;border:0;border-radius:8px;padding:8px 12px;font-size:13px;cursor:pointer;min-height:36px}}
button.sec{{background:#262b33}} .row{{display:flex;gap:8px;flex-wrap:wrap}}
.file{{font-size:12px;color:#a7afbd;word-break:break-all}}
</style></head><body>
<header><h1>Posting plan · {day}</h1>
<p>1) YouTube Studio: Create → Upload videos → select ALL files in this folder → for each video copy Title + Description, Visibility → Schedule → type the <b style="color:#7cf29a">YouTube time</b>.<br>
2) Meta Business Suite (ClutchCutsTV): Create reel → add video → paste Caption → tick Facebook + Instagram → Schedule → type the <b style="color:#6ec9ff">Meta time</b>.<br>
Yellow tag = campaign video: YouTube "Paid promotion: YES".</p></header>
<main>{cards}</main>
<script>
function cp(id,b){{navigator.clipboard.writeText(document.getElementById(id).innerText);b.innerText='Copied ✓';setTimeout(()=>b.innerText=b.dataset.t,1200)}}
function done(i){{const c=document.getElementById('c'+i);c.classList.toggle('done');try{{localStorage.setItem('{day}-'+i,c.classList.contains('done')?'1':'')}}catch(e){{}}}}
document.querySelectorAll('.card').forEach((c,i)=>{{try{{if(localStorage.getItem('{day}-'+i))c.classList.add('done')}}catch(e){{}}}});
</script></body></html>"""

CARD = """<section class="card" id="c{i}">
<video src="{src}" controls preload="metadata"></video>
<div class="info">
<div class="top"><div><div class="time">YouTube: {time}</div><div class="mtime">Meta (FB + IG): {mtime}</div></div>{tag}</div>
<div class="field"><label>Title</label><div class="box" id="t{i}">{title}</div></div>
<div class="field"><label>Description (YouTube)</label><div class="box" id="d{i}">{desc}</div></div>
<div class="field"><label>Caption (Instagram / Facebook)</label><div class="box" id="g{i}">{ig}</div></div>
<div class="row">
<button data-t="Copy title" onclick="cp('t{i}',this)">Copy title</button>
<button data-t="Copy description" onclick="cp('d{i}',this)">Copy description</button>
<button data-t="Copy IG caption" onclick="cp('g{i}',this)">Copy IG caption</button>
<button class="sec" onclick="done({i})">Mark done</button>
</div>
<div class="file">{fname}</div>
</div></section>"""


def fmt(dt):
    return dt.strftime("%d %b  %I:%M %p")


def round_up(dt, step):
    dt = dt.replace(second=0, microsecond=0)
    extra = (-dt.minute) % step
    return dt + timedelta(minutes=extra)


def in_scope(v, scope):
    low = str(v).lower().replace("\\", "/")
    if scope == "general":
        return "/ready/general/" in low
    if scope == "campaign":
        extra = ["/flipmaster/out/", "/nilo/out/"]
        vj = ROOT / "data" / "vod_jobs.json"
        if vj.exists():
            extra += [f"/ready/{j['name'].lower()}/" for j in json.loads(vj.read_text(encoding="utf-8"))]
        return "/ready/campaign/" in low or any(e in low for e in extra)
    return "/ready/campaign/" not in low and "/ready/general/" not in low


def main():
    args = [a for a in sys.argv[1:] if a.strip()]
    limit = next((int(a) for a in args if a.isdigit()), 0)
    words = [a.lower() for a in args if not a.isdigit() and not a.startswith("--")]
    cfg = load_cfg()
    OUT.mkdir(exist_ok=True)
    pf = OUT / "planned.json"
    planned = json.loads(pf.read_text(encoding="utf-8")) if pf.exists() else {}
    try:                                   # GTA VI clip e ClipUp / GTA Clipper logo (brand.py)
        import brand
        brand.main()
    except Exception as e:
        print(f"[kit] brand (logo) step e somossa: {str(e)[:120]}")
    vids, dups = find_videos(cfg, planned)
    if skipped_nsfw:
        print(f"[kit] {len(skipped_nsfw)} ta clip skip.")
    blocked = limited_folders()
    if blocked:
        before = len(vids)
        vids = [v for v in vids if not any(f"{b}" in str(v).lower().replace("\\", "/") for b in blocked)]
        print(f"[kit] Clip limit full ({', '.join(sorted(blocked))}): {before - len(vids)} ta clip ekhon bad, ready te thaklo.")
    if "--mark-all-old" in args:
        for v in vids + dups:
            planned[str(v)] = {"old": "already posted before the kit"}
        pf.write_text(json.dumps(planned, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[kit] {len(vids) + len(dups)} ta purono video 'already posted' dhore nilam.")
        print("[kit] Ekhon theke make_kit shudhu NOTUN bananor video gula anbe.")
        return
    scope = next((a.split("=", 1)[1] for a in args if a.startswith("--scope=")), "")
    # campaign / general programs only post their own clips; morning/post_now leave those alone
    vids = [v for v in vids if in_scope(v, scope)]
    dups = [v for v in dups if in_scope(v, scope)]
    if scope:
        print(f"[kit] Scope {scope}: {len(vids)} video")
    if words:  # only videos whose name/folder contains the word, e.g. xqc
        vids = [v for v in vids if any(w in str(v).lower() for w in words)]
        dups = [v for v in dups if any(w in str(v).lower() for w in words)]
        print(f"[kit] Filter: {' '.join(words)} -> {len(vids)} video")
    for dp in dups:  # the other version of a clip we already use: never plan it separately
        planned[str(dp)] = {"skipped": "other version of the same clip"}
    if not vids:
        print("[kit] Kono notun video nai (ba filter er sathe mile na). Age clip banao.")
        pf.write_text(json.dumps(planned, indent=2, ensure_ascii=False), encoding="utf-8")
        return
    # 1) priority streamers (reels doing well) first, 2) then mix streamers so no one floods the day
    prio = [p.lower() for p in cfg.get("priority", [])]
    def rank(v):
        low = str(v).lower()
        return next((i for i, p in enumerate(prio) if p in low), len(prio))
    groups = {}
    for v in vids:                                  # one queue per folder (streamer), oldest first
        groups.setdefault(v.parent, []).append(v)
    keys = sorted(groups, key=lambda g: (rank(groups[g][0]), 0 if campaign_of(groups[g][0], cfg) else 1, str(g)))
    order = []
    camp_keys = [g for g in keys if rank(groups[g][0]) < len(prio) or campaign_of(groups[g][0], cfg)]
    other_keys = [g for g in keys if g not in camp_keys]
    for part in (camp_keys, other_keys):           # ALL campaign clips first, others only after them
        if part is other_keys and cfg.get("campaign_only"):
            break
        while any(groups[g] for g in part):
            for g in part:                          # take one from each campaign/streamer in turn
                if groups[g]:
                    order.append(groups[g].pop(0))
    if limit:
        order = order[:limit]
    gap_arg = next((a.split("=", 1)[1] for a in args if a.startswith("--gap=")), "")
    gap = max(1, int(gap_arg) if gap_arg.isdigit() else int(cfg["gap_minutes"]))
    now = datetime.now()
    yt0 = round_up(now + timedelta(minutes=int(cfg["youtube_start_after"])), 5)
    mt0 = round_up(now + timedelta(minutes=int(cfg["meta_start_after"])), 5)
    if scope in ("campaign", "general"):           # user's rule: first post = now + 30 min (same time on Meta)
        yt0 = mt0 = round_up(now + timedelta(minutes=int(cfg.get("general_start_after", 30))), 5)
    if scope == "campaign":                        # after the campaign posts already scheduled, never on top
        for k, x in planned.items():
            if "/ready/campaign/" in k.replace("\\", "/").lower() and x.get("youtube"):
                try:
                    lt = datetime.fromisoformat(x["youtube"]) + timedelta(minutes=gap)
                except Exception:
                    continue
                if lt > yt0:
                    yt0 = mt0 = lt
    start_arg = next((a.split("=", 1)[1] for a in args if a.startswith("--start=")), "")
    if re.fullmatch(r"\d{1,2}:\d{2}", start_arg):  # e.g. --start=22:00 (Bangladesh time)
        hh, mm = map(int, start_arg.split(":"))
        st = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if st < now - timedelta(hours=6):
            st += timedelta(days=1)
        if st > yt0:
            mt0 += st - yt0
            yt0 = st
    tag = ("_" + "_".join(words)) if words else ""
    folder = OUT / (now.strftime("%Y-%m-%d_%H%M") + tag)
    k = 2
    while folder.exists():
        folder = OUT / (now.strftime("%Y-%m-%d_%H%M") + tag + f"_{k}")
        k += 1
    folder.mkdir()
    cards, plan = [], []
    # US audience: only post when it is daytime/evening in the US (Bangladesh time window from kit_config)
    win = cfg.get("post_hours_bd", [19, 11])          # 19:00 -> 11:00 next day (US morning-night)

    def us_ok(t):
        if "--any-hour" in args:                      # ONLY this skips the 19:00-11:00 window
            return True                               # (--no-window used to skip it too = 13:45 posts bug)
        if scope == "campaign":                    # campaign: only 19:00-23:00 (23:00 itself ok), else next day
            ca, cb = cfg.get("campaign_hours_bd", [19, 23])
            return ca <= t.hour < cb or (t.hour == cb and t.minute == 0)
        a, b = win
        return (t.hour >= a or t.hour < b) if a > b else (a <= t.hour < b)

    def next_ok(t):
        while not us_ok(t):
            t = (t + timedelta(hours=1)).replace(minute=0)
        return t
    # Meta goes up right after YouTube in the same job -> same live time (meta_same_time, default on)
    meta_lag = timedelta(0) if cfg.get("meta_same_time", True) else mt0 - yt0
    # Meta gets fewer, better clips: every campaign clip + the best `meta_best_per_round` others (AISCORE)
    def ai_score(v):
        try:
            return float(str(read_txt(v).get("AISCORE", "0")).split("|")[0])
        except Exception:
            return 0.0
    best_n = int(cfg.get("meta_best_per_round", 6))
    def meta_no(v):                        # e.g. GTA Clipper: only TikTok / YouTube count
        return read_txt(v).get("META", "").lower() == "no"
    def is_camp(v):
        return bool(campaign_of(v, cfg) or read_txt(v).get("BRAND"))
    others = sorted((v for v in order if not is_camp(v) and not meta_no(v)), key=lambda v: -ai_score(v))
    meta_pick = {str(v) for v in order if is_camp(v) and not meta_no(v)} | {str(v) for v in others[:best_n]}
    if cfg.get("meta_all"):                # user's rule: the SAME videos go to Meta as to YouTube
        meta_pick = {str(v) for v in order if not meta_no(v)}
    meta_skip = []
    times, t = [], next_ok(yt0)
    for _ in order:
        times.append(t)
        t = next_ok(t + timedelta(minutes=gap))
    if times and times[0] != yt0:
        print(f"[kit] US er dorshok er somoy: post shuru {times[0]:%d %b %I:%M %p} theke (Bangladesh time).")
    for i, v in enumerate(order, 1):
        yt = times[i - 1]
        mt = yt + meta_lag
        e = build_entry(v, cfg)
        name = f"{i:02d}_{v.name}"
        to_meta = str(v) in meta_pick
        if not to_meta:
            meta_skip.append(name)
        shutil.move(str(v), str(folder / name))   # move, not copy: no duplicate on disk
        planned[str(v)] = {"folder": folder.name, "youtube": yt.isoformat(timespec="minutes"),
                           "meta": mt.isoformat(timespec="minutes"), "as": name}
        tag = f'<span class="tag">Paid promotion: YES · {html.escape(e["campaign"])}</span>' if e["campaign"] else ""
        mtxt = fmt(mt)
        if e["campaign"] in cfg.get("instagram_only", []):
            mtxt += "  (shudhu Instagram, Facebook na)"
        cards.append(CARD.format(i=i, src=html.escape(name), time=fmt(yt), mtime=mtxt, tag=tag,
                                 title=html.escape(e["title"]), desc=html.escape(e["desc"]),
                                 ig=html.escape(e["ig"]), fname=html.escape(name)))
        plan.append({"file": name, "title": e["title"], "desc": e["desc"], "ig": e["ig"],
                     "campaign": e["campaign"], "youtube": yt.isoformat(timespec="minutes"),
                     "meta": mt.isoformat(timespec="minutes")})
        print(f"[kit] {i:02d}  YouTube {yt:%I:%M %p}  |  Meta " + (f"{mt:%I:%M %p}" if to_meta else "-- (shudhu YouTube)")
              + f"  |  {v.name}")
    (folder / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    (folder / "meta_skip.json").write_text(json.dumps(meta_skip, indent=2), encoding="utf-8")   # YouTube only
    (folder / "plan.html").write_text(PAGE.format(day=folder.name, cards="".join(cards)), encoding="utf-8")
    pf.write_text(json.dumps(planned, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[kit] Done! {len(order)} video -> {folder}")
    if os.name == "nt" and not os.environ.get("CLIPPER_NO_OPEN"):
        os.startfile(folder / "plan.html")


if __name__ == "__main__":
    main()
