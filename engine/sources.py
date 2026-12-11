"""
v2: WHAT to clip and WHERE in it (lessons from 27 Nov, now automatic).
  twitch creator  -> latest VOD that is GTA 6 (game OR title, Kai's GTA stream was filed as 'Just Chatting')
  youtube creator -> latest video/stream whose title matches 'must'; only_new = skip if already clipped
  hot spots       -> Twitch: where viewers made clips (most views first); YouTube: 'most replayed' heatmap
  window          -> 20 min around the best UNUSED hot spot (each run takes the next one); no hot spots ->
                     next unused part after the intro.  Used windows: data/windows_done.json
"""
import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DONE = ROOT / "data" / "windows_done.json"
GQL = "https://gql.twitch.tv/gql"
CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
GTA_TITLE = r"GTA ?(6|VI)\b|Grand Theft Auto VI"


def log(m):
    print(f"[source] {m}", flush=True)


def gql(query, variables):
    req = urllib.request.Request(GQL, data=json.dumps({"query": query, "variables": variables}).encode(),
                                 headers={"Client-Id": CLIENT_ID, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def done_list():
    return json.loads(DONE.read_text(encoding="utf-8")) if DONE.exists() else []


def mark_done(key):
    d = done_list()
    if key not in d:
        d.append(key)
        DONE.parent.mkdir(exist_ok=True)
        DONE.write_text(json.dumps(d, indent=1), encoding="utf-8")


# ----------------------------------------------------------------- Twitch
def twitch_latest_gta(login, title_must=GTA_TITLE, max_age_days=10):
    """Latest archive VOD that is GTA 6 -> dict(id, url, title, length, game) or None."""
    from datetime import datetime, timezone
    d = gql("query($l:String!){user(login:$l){videos(first:10,type:ARCHIVE){edges{node{id title createdAt "
            "lengthSeconds game{name}}}}}}", {"l": login})
    edges = ((((d.get("data") or {}).get("user") or {}).get("videos") or {}).get("edges")) or []
    for e in edges:
        n = e["node"]
        game = ((n.get("game") or {}).get("name")) or ""
        if game.lower() == "grand theft auto vi" or re.search(title_must or GTA_TITLE, n["title"] or "", re.I):
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(n["createdAt"].replace("Z", "+00:00"))).days
            if age > max_age_days:
                return None
            return {"id": n["id"], "url": f"https://www.twitch.tv/videos/{n['id']}", "title": n["title"],
                    "length": int(n["lengthSeconds"] or 0), "game": game or "Grand Theft Auto VI"}
    return None


def twitch_hotspots(login, vod_id):
    """[(offset_sec, views)] of viewer-made clips inside this VOD, most viewed first."""
    out = []
    for period in ("LAST_WEEK", "ALL_TIME"):
        try:
            d = gql("query($l:String!,$p:ClipsPeriod){user(login:$l){clips(first:100,criteria:{period:$p,sort:VIEWS_DESC})"
                    "{edges{node{viewCount videoOffsetSeconds video{id} game{name}}}}}}", {"l": login, "p": period})
            edges = ((((d.get("data") or {}).get("user") or {}).get("clips") or {}).get("edges")) or []
            out = [(int(e["node"]["videoOffsetSeconds"] or 0), int(e["node"]["viewCount"] or 0)) for e in edges
                   if (e["node"].get("video") or {}).get("id") == str(vod_id)
                   # streamer switched game mid-VOD (summit1g: GTA6 title, WoW at 11h) -> only GTA clips count
                   and re.search(r"grand theft auto|gta", ((e["node"].get("game") or {}).get("name") or "gta"), re.I)]
        except Exception as e:
            log(f"Twitch clips porte parlam na: {str(e)[:80]}")
        if out:
            break
    return sorted(out, key=lambda x: -x[1])


# ----------------------------------------------------------------- YouTube
def _ydl(opts):
    import yt_dlp
    base = {"quiet": True, "no_warnings": True, "skip_download": True, "remote_components": ["ejs:github"]}
    base.update(opts)
    return yt_dlp.YoutubeDL(base)


def youtube_latest(tab_url, must=GTA_TITLE, look=8):
    """Latest video on a channel tab (/videos or /streams) whose title matches 'must'."""
    with _ydl({"extract_flat": True, "playlistend": look}) as y:
        info = y.extract_info(tab_url, download=False)
    for e in info.get("entries") or []:
        if e.get("id") and re.search(must or GTA_TITLE, e.get("title") or "", re.I):
            if (e.get("live_status") or "") == "is_live":
                continue                                    # still live -> VOD not ready
            return {"id": e["id"], "url": f"https://www.youtube.com/watch?v={e['id']}", "title": e.get("title", ""),
                    "length": int(e.get("duration") or 0)}
    return None


def youtube_hotspots(url):
    """[(start_sec, value)] from YouTube's 'most replayed' heatmap (empty if YouTube has none)."""
    try:
        with _ydl({}) as y:
            info = y.extract_info(url, download=False)
        hm = info.get("heatmap") or []
        length = int(info.get("duration") or 0)
        return sorted(((int(h["start_time"]), float(h["value"])) for h in hm), key=lambda x: -x[1]), length
    except Exception as e:
        log(f"YouTube heatmap paoa gelo na: {str(e)[:80]}")
        return [], 0


# ----------------------------------------------------------------- window
def fmt(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def pick_window(url, length, hot, minutes):
    """(start_sec, minutes, why) for the next unused window, or None if the video is used up."""
    used = [x for x in done_list() if x.startswith(url + "@")]
    used_starts = [int(x.rsplit("@", 1)[1]) for x in used]
    W = minutes * 60
    if length and length <= W + 120:                         # short video (Foltyn ~15 min): take all of it
        return (None if 0 in used_starts else (0, max(1, round(length / 60) + 1), "pura video"))

    def free(a):
        return all(abs(a - u) >= W * 0.75 for u in used_starts)
    for off, score in hot:
        a = max(0, off - 60)                                 # moment starts ~1 min into the window
        if length:
            a = min(a, max(0, length - W))
        if free(a):
            return a, minutes, f"hot spot {fmt(off)} ({score:g})"
    a = int(max(600, (length or 0) * 0.08))                  # no hot spot left: next part after the intro
    while length and a + 120 < length:
        if free(a):
            return a, minutes, "porer ongsho (hot spot nai)"
        a += W
    if not length and free(a):
        return a, minutes, "shuru theke"
    return None


def plan(creator, minutes):
    """Creator config -> dict(url, start, mins, why, title, game) or None (with a log line why)."""
    src = creator.get("source", {})
    label = creator.get("label", creator["key"])
    if src.get("twitch"):
        v = twitch_latest_gta(src["twitch"], src.get("title_must"))
        if not v:
            log(f"{label}: gato 10 din e kono GTA 6 VOD nai - bad.")
            return None
        hot = twitch_hotspots(src["twitch"], v["id"])
        length = v["length"]
    elif src.get("youtube"):
        v = youtube_latest(src["youtube"], src.get("must"))
        if not v:
            log(f"{label}: GTA 6 video paoa gelo na - bad.")
            return None
        if src.get("only_new") and any(x.startswith(v["url"] + "@") for x in done_list()):
            log(f"{label}: notun video nai (shesh ta '{v['title'][:50]}' age clip kora) - bad.")
            return None
        hot, length = youtube_hotspots(v["url"])
        length = length or v["length"]
        v["game"] = "Grand Theft Auto VI"
    else:
        return None
    w = pick_window(v["url"], length, hot, minutes)
    if not w:
        log(f"{label}: '{v['title'][:50]}' er shob ongsho age clip kora - bad.")
        return None
    a, mins, why = w
    log(f"{label}: '{v['title'][:55]}' {fmt(a)} theke {mins} min ({why})")
    return {"url": v["url"], "start": a, "mins": mins, "why": why, "title": v["title"], "game": v.get("game", "")}
