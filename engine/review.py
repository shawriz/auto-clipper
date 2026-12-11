"""
v2 REVIEW tool (Claude uses it when you say "review koro"; you can use it too).
  python engine\\review.py list                     what is waiting in review\\
  python engine\\review.py sheets                   8 frames + spoken words per clip -> review\\_sheets\\
  python engine\\review.py ok   <clip> [--title "new title"]   approve -> ready\\ (REVIEWED, posted by the app)
  python engine\\review.py no   <clip> "reason"     reject -> rejected\\review\\
  python engine\\review.py recut <creator> <job> <start_s> <end_s> "title" [--hook "..."] [--face left|right|x,y,w,h]
<clip> = file name (or a unique part of it) inside review\\.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
REVIEW = ROOT / "review"
SHEETS = REVIEW / "_sheets"


def clips():
    return sorted(p for p in REVIEW.rglob("*_SHORT.mp4") if "_sheets" not in p.parts)


def txt_of(mp4):
    return mp4.with_name(mp4.name[:-len("_SHORT.mp4")] + ".txt")


def info(t):
    d = {}
    for l in t.read_text(encoding="utf-8", errors="ignore").splitlines() if t.exists() else []:
        m = re.match(r"([A-Z ]+):\s*(.*)", l)
        if m:
            d.setdefault(m.group(1).strip(), m.group(2).strip())
    return d


def find(part):
    hits = [p for p in clips() if part in p.name]
    if len(hits) != 1:
        sys.exit(f"'{part}' -> {len(hits)} ta clip mile; aro nirdishto nam dao.")
    return hits[0]


def ts(t):
    n = 0.0
    for x in str(t).split(":"):
        n = n * 60 + float(x)
    return n


def dur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def said(i):
    job = ROOT / "jobs" / i.get("JOB", "")
    m = re.match(r"([\d:.]+) - ([\d:.]+)", i.get("SOURCE TIME", ""))
    w = job / "words.json"
    if not (m and w.exists()):
        return ""
    a, b = ts(m.group(1)), ts(m.group(2))
    words = json.loads(w.read_text(encoding="utf-8"))
    return " ".join(x.get("w", "") for x in words if a - 0.3 <= x.get("s", 0) <= b)


def cmd_list():
    cs = clips()
    if not cs:
        print("review\\ khali.")
    for p in cs:
        i = info(txt_of(p))
        print(f"{p.parent.name:16s} {dur(p):5.1f}s  {i.get('TITLE', '')[:50]:50s}  {p.name}")


def cmd_sheets():
    SHEETS.mkdir(parents=True, exist_ok=True)
    for p in clips():
        t = txt_of(p)
        i = info(t)
        if not i.get("NSFW"):                               # e.g. ranking videos: nudity check first
            import nsfw_check
            what, worst, label = nsfw_check.blur_nudity(p)
            res = {"clean": "ok 0.00", "blurred": f"ok blurred {worst:.2f} {label}",
                   "drop": f"BAD {worst:.2f} {label}"}[what]
            with open(t, "a", encoding="utf-8") as fh:
                fh.write(f"\nNSFW: {res}")
            i["NSFW"] = res
        d = max(dur(p), 1)
        out = SHEETS / (p.stem + ".jpg")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(p), "-vf",
                        f"fps={8 / d},scale=270:-1,tile=8x1", "-frames:v", "1", str(out)])
        print(f"### {p.parent.name}/{p.name}  ({d:.1f}s)\n{t.read_text(encoding='utf-8', errors='ignore')}\n"
              f"SAID: {said(i)[:500]}\nSHEET: {out}\n")


def dest_for(p, i):
    mode = i.get("MODE", "general" if p.parent.name.startswith("ranking_") else "campaign")
    return ROOT / "ready" / ("general" if mode == "general" else "campaign") / p.parent.name


def cmd_ok(part, title=None):
    p = find(part)
    t = txt_of(p)
    i = info(t)
    lines = [l for l in t.read_text(encoding="utf-8").splitlines() if not l.startswith(("REVIEWED:", "HIT:", "AISCORE:"))]
    if title:
        old = i.get("TITLE", "")
        lines = [f"TITLE: {title}" if l.startswith("TITLE:") else
                 (l.replace(old, title) if l.startswith("CAPTION:") and old else l) for l in lines]
    lines.append("REVIEWED: ok")
    t.write_text("\n".join(lines), encoding="utf-8")
    d = dest_for(p, i)
    d.mkdir(parents=True, exist_ok=True)
    shutil.move(str(p), d / p.name)
    shutil.move(str(t), d / t.name)
    print(f"OK -> {d.relative_to(ROOT)}\\{p.name}")


def cmd_no(part, why):
    p = find(part)
    t = txt_of(p)
    with open(t, "a", encoding="utf-8") as fh:
        fh.write(f"\nREJECTED: {why}")
    d = ROOT / "rejected" / "review"
    d.mkdir(parents=True, exist_ok=True)
    shutil.move(str(p), d / p.name)
    shutil.move(str(t), d / t.name)
    print(f"NO  -> rejected\\review\\{p.name}  ({why})")


def cmd_recut(key, job, a, b, title, hook=None, face=None):
    import clipper as C
    import config
    import make_clips as M
    c = config.creator(key) or {"key": key, "label": key, "source": {"twitch": key}, "overlay": None,
                                "logo": "clipup", "credit": f"twitch.tv/{key}", "mode": "general",
                                "caption": "{title} 😂 🎥 twitch.tv/" + key, "hashtags": "#gta6 #twitch #gaming"}
    jd = ROOT / "jobs" / job
    meta = json.loads((jd / "clips.json").read_text(encoding="utf-8")) if (jd / "clips.json").exists() else {}
    clip = {"start": float(a), "end": float(b), "title": title, "hook": hook or title,
            "caption": c["caption"].replace("{title}", title), "hashtags": c["hashtags"]}
    p = {"url": meta.get("source_url", ""), "start": 0, "why": "recut by Claude", "title": "GTA 6",
         "game": "Grand Theft Auto VI", "tag": f"r{int(float(a))}"}
    M.deliver(C, c, p, jd, [clip], face=face)


def main():
    a = sys.argv[1:]
    if not a or a[0] == "list":
        return cmd_list()
    if a[0] == "sheets":
        return cmd_sheets()
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    if a[0] == "ok":
        return cmd_ok(a[1], opt("--title"))
    if a[0] == "no":
        return cmd_no(a[1], a[2] if len(a) > 2 else "weak")
    if a[0] == "recut":
        return cmd_recut(a[1], a[2], a[3], a[4], a[5], opt("--hook"), opt("--face"))
    print(__doc__)


if __name__ == "__main__":
    main()
