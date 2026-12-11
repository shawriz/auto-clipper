"""
LOGO CAMPAIGN (ClipUp / GTA Clipper) - GTA 6 gameplay clip e campaign er logo boshay.

posting_kit.py post er age nije chalay. Hate chalate:  python brand.py      (ki korbe dekhte: --dry)

Ki kore:
  ready\\ er protiti clip (campaign streamer / ranking / Puffco VOD bade) ->
  Twitch theke dekhe clip ta GTA VI er kina (live stream er game, ba Twitch clip er game) ->
  GTA VI hole ClipUp ar GTA Clipper er moddhe palakrome (jar kom ache take) ekta logo boshay,
  caption e campaign er hashtag / link boshay.  Ek clip e EKTAI logo (dui campaign e "onnor watermark" mana).

Logo file:  overlays\\clipup.png  ,  overlays\\gtaclipper.png
  Logo file na thakle oi campaign bad (onnota chole).  Settings: kit_config.json -> "brands".
"""

import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
READY = ROOT / "ready"
STATE = ROOT / "data" / "brand_state.json"
GQL = "https://gql.twitch.tv/gql"
CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
GTA6 = "grand theft auto vi"

# width = logo er chowra (video chowrar %), pos = kothay. Logo ke kokhono tana / kata / rong bodlano hoy na.
BRANDS = {
    "clipup": {"logo": "overlays/clipup.png", "width": 0.55, "pos": "bottom",
               "hashtags": "#gta6 #clipup", "line": "", "meta": True},
}


def log(m):
    print(f"[brand] {m}", flush=True)


def cfg():
    b = {k: dict(v) for k, v in BRANDS.items()}
    try:
        kc = json.loads((ROOT / "data" / "kit_config.json").read_text(encoding="utf-8"))
        for k, v in (kc.get("brands") or {}).items():
            b.setdefault(k, {}).update(v)
    except Exception:
        pass
    return {k: v for k, v in b.items() if v.get("on", True) and (ROOT / v["logo"]).is_file()}


def skip_folders():
    """Campaign streamer / VOD folder: tader nijer campaign ache, logo campaign na."""
    out = {"flipmaster", "nilo", "campaign"}
    try:
        cc = json.loads((ROOT / "data" / "cr_config.json").read_text(encoding="utf-8"))
        out |= {f.lower() for c in cc["campaigns"].values() for f in c.get("folders", [])}
    except Exception:
        pass
    try:                                       # fixed sponsor VODs (Puffco, SypherPK, Expedia ...)
        out |= {j["name"].lower() for j in json.loads((ROOT / "data" / "vod_jobs.json").read_text(encoding="utf-8"))}
    except Exception:
        pass
    return out


def gql(query, variables):
    req = urllib.request.Request(GQL, data=json.dumps({"query": query, "variables": variables}).encode(),
                                 headers={"Client-Id": CLIENT_ID, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


_cache = {}


def game_of(txt):
    """Game name from Twitch: clip link -> that clip's game; channel -> live game (else last stream's)."""
    text = "\n".join(l for l in txt if l.startswith(("FULL VIDEO:", "CREDIT:")))
    m = re.search(r"twitch\.tv/\w+/clip/([A-Za-z0-9_-]+)|clips\.twitch\.tv/([A-Za-z0-9_-]+)", text)
    try:
        if m:
            slug = m.group(1) or m.group(2)
            if slug not in _cache:
                d = gql("query($s:ID!){clip(slug:$s){game{name}}}", {"s": slug})
                _cache[slug] = (((d.get("data") or {}).get("clip") or {}).get("game") or {}).get("name", "")
            return _cache[slug]
        m = re.search(r"twitch\.tv/(?!videos/)([A-Za-z0-9_]+)", text)
        if not m:
            return ""
        ch = m.group(1).lower()
        if ch not in _cache:
            d = gql("query($l:String!){user(login:$l){stream{game{name}} lastBroadcast{game{name}}}}", {"l": ch})
            u = (d.get("data") or {}).get("user") or {}
            g = ((u.get("stream") or {}).get("game") or {}).get("name") \
                or ((u.get("lastBroadcast") or {}).get("game") or {}).get("name") or ""
            _cache[ch] = g
        return _cache[ch]
    except Exception as e:
        log(f"  Twitch theke game jana gelo na: {str(e)[:80]}")
        return ""


def txt_of(mp4):
    for t in (mp4.with_suffix(".txt"), mp4.with_name(re.sub(r"_(SHORT|SPLIT)$", "", mp4.stem) + ".txt")):
        if t.exists():
            return t
    return None


def size_of(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    w, h = r.stdout.strip().split(",")[:2]
    return int(w), int(h)


def burn(mp4, b):
    """Logo ta pura clip jure, shob kichur UPORE (caption / facecam / end card er niche chapa pore na)."""
    W, H = size_of(mp4)
    lw = int(W * b["width"]) // 2 * 2
    if b["pos"] == "bottom-right":
        xy = f"W-w-{int(W * 0.03)}:H-h-{int(H * 0.07)}"
    else:
        xy = f"(W-w)/2:H-h-{int(H * 0.12)}"
    tmp = mp4.with_name(mp4.stem + "_brandtmp.mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-loop", "1", "-i", str(ROOT / b["logo"]),
           "-filter_complex", f"[1:v]format=rgba,scale={lw}:-1[lg];[0:v][lg]overlay={xy}:shortest=1[v]",
           "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-c:a", "copy", "-movflags", "+faststart", str(tmp)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 10000:
        raise RuntimeError((r.stderr or "ffmpeg failed")[-200:])
    os.replace(tmp, mp4)


def fix_txt(t, name, b):
    lines = t.read_text(encoding="utf-8", errors="ignore").splitlines()
    out, had_tags = [], False
    for l in lines:
        if l.startswith("HASHTAGS:"):
            have = l.split(":", 1)[1].strip()
            add = " ".join(h for h in b["hashtags"].split() if h.lower() not in have.lower())
            l = f"HASHTAGS: {b['hashtags'] if not have else (add + ' ' + have).strip()}"
            had_tags = True
        if l.startswith("CAPTION:") and b.get("line") and b["line"] not in l:
            l = l + "  |  " + b["line"]
        out.append(l)
    if not had_tags:
        out.append(f"HASHTAGS: {b['hashtags']}")
    if b.get("line") and not any(l.startswith("CAPTION:") for l in out):
        out.insert(1, f"CAPTION: {b['line']}")
    out.append(f"BRAND: {name}")
    if not b.get("meta", True):
        out.append("META: no")
    t.write_text("\n".join(out), encoding="utf-8")


def main(dry=False):
    brands = cfg()
    if not brands:
        log("Kono logo file nai (overlays\\clipup.png / overlays\\gtaclipper.png) - kichu korlam na.")
        return 0
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    skip = skip_folders()
    done = 0
    for mp4 in sorted(READY.rglob("*.mp4")):
        parts = [p.lower() for p in mp4.relative_to(READY).parts[:-1]]
        if mp4.stem.endswith("_brandtmp") or set(parts) & skip or any(p.startswith("ranking") for p in parts):
            continue
        t = txt_of(mp4)
        if not t:
            continue
        lines = t.read_text(encoding="utf-8", errors="ignore").splitlines()
        if any(l.startswith("BRAND:") for l in lines):
            continue
        if not any(l.startswith("NSFW: ok") for l in lines):   # nudity check er age logo na
            continue
        g = game_of(lines)
        if g.lower() != GTA6:
            continue
        # SHORT + SPLIT of the same clip share one txt -> same brand for both
        base = re.sub(r"_(SHORT|SPLIT)$", "", mp4.stem)
        twin = [p for p in (mp4.with_name(base + "_SHORT.mp4"), mp4.with_name(base + "_SPLIT.mp4"))
                if p.exists()] or [mp4]
        name = min(brands, key=lambda k: state.get(k, 0))
        log(f"{mp4.parent.name}/{mp4.name}: GTA VI -> {name}")
        if dry:
            continue
        try:
            for v in twin:
                burn(v, brands[name])
            fix_txt(t, name, brands[name])
            state[name] = state.get(name, 0) + 1
            STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
            done += 1
        except Exception as e:
            log(f"  logo boshano gelo na: {str(e)[:150]}")
    log(f"{done} ta clip e logo boshalam." if done else "Notun GTA VI clip nai (logo lagbe emon).")
    return done


if __name__ == "__main__":
    main(dry="--dry" in sys.argv)
