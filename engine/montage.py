"""
Montage Maker (free) - fast vertical clips from a campaign's own short gameplay clips.
-----------------------------------------------------------------------------------
Made for "Flip Master" (Content Rewards), works for any game campaign that gives
short gameplay clips + a music track + a logo.

Folder (e.g. D:\\Clipping\\flipmaster) needs:
  - the gameplay .mp4 clips
  - one music file (.wav/.mp3)          -> background music
  - logo image (black or transparent background)
  - montage.json                         -> what to make (recipes); created with defaults if missing

Usage:  python montage.py D:\\Clipping\\flipmaster
Output: <folder>\\out\\<name>.mp4 + .txt (caption, hashtags, reminders)
"""

import json
import random
import os
import re
import subprocess
import sys
from pathlib import Path

W, H, FPS = 1080, 1920, 30
END_LEN = 2.6


def log(m):
    print(f"[montage] {m}", flush=True)


def run(cmd, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-900:])


def duration(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(p)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def ass_time(t):
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def clean(t):
    t = "".join(ch for ch in str(t) if ord(ch) < 0x2190)
    return re.sub(r"\s+", " ", t).strip().replace("{", "(").replace("}", ")")


# ----------------------------------------------------------------- logo: cut out the black background
def prepare_logo(folder, cfg):
    src = None
    if cfg.get("logo"):
        src = folder / cfg["logo"]
    else:
        imgs = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
        # a logo is mostly black/empty around a coloured centre
        try:
            import cv2
            best = None
            for p in imgs:
                im = cv2.imread(str(p))
                if im is None:
                    continue
                dark = (im.max(axis=2) < 25).mean()
                if dark > 0.45 and (best is None or dark > best[0]):
                    best = (dark, p)
            src = best[1] if best else None
        except Exception:
            src = imgs[0] if imgs else None
    if not src or not src.exists():
        return None
    out = folder / "_work" / "logo_cut.png"
    out.parent.mkdir(exist_ok=True)
    try:
        import cv2
        import numpy as np
        im = cv2.imread(str(src), cv2.IMREAD_UNCHANGED)
        if im.ndim == 3 and im.shape[2] == 3:
            mx = im.max(axis=2).astype("float32")
            alpha = np.clip((mx - 18) * 6, 0, 255).astype("uint8")
            im = np.dstack([im, alpha])
        a = im[:, :, 3]
        ys, xs = np.where(a > 40)
        if len(xs):
            pad = 10
            im = im[max(0, ys.min() - pad):ys.max() + pad, max(0, xs.min() - pad):xs.max() + pad]
        cv2.imwrite(str(out), im)
        return out
    except Exception as e:
        log(f"Logo cut failed ({e}); using it as is.")
        return src


# ----------------------------------------------------------------- recipes
DEFAULT_CONFIG = {
    "game": "FLIP MASTER",
    "banner": "WISHLIST ON STEAM",
    "end_line1": "WISHLIST NOW ON STEAM",
    "end_line2": "Early Access",
    "music": "",
    "logo": "",
    "caption": "Flip Master is in Early Access on Steam - wishlist it now! 🤸",
    "hashtags": "#flipmaster #steam #indiegame #gaming #fails",
    "reminders": [
        "Turn ON the paid-partnership label (YouTube: 'Includes paid promotion', Instagram: 'Paid partnership').",
        "Keep the post live for at least 60 days.",
        "Post in English, aim for US/UK/EU (Bangladesh time 6-9 AM)."
    ],
    "videos": [
        {"name": "fails_that_hurt", "hook": "Trampoline fails that HURT",
         "clips": ["PlaygroundCrash", "Hilight_01", "Hilight_03", "OldManAtTheAlley", "SuperheroAtTheLandfill"]},
        {"name": "harder_than_it_looks", "hook": "This game is way harder than it looks",
         "clips": ["Hilight_06:0-7.5", "Hilight_02", "Hilight_04"]},
        {"name": "physics_are_broken", "hook": "The physics in this game are BROKEN",
         "clips": ["Hilight_05", "DaveAtTheTrampolinePark", "Hilight_08"]},
        {"name": "pov_dad_bought_trampoline", "hook": "POV: dad finally bought a trampoline",
         "clips": ["OldManAtTheAlley", "PlaygroundCrash", "Hilight_03", "DaveAtTheTrampolinePark"]},
        {"name": "rate_the_landing", "hook": "Rate these landings 1-10",
         "clips": ["NightForestDoubleTrampoline", "Hilight_07", "Hilight_01"]},
        {"name": "wait_for_it", "hook": "Wait for it...",
         "clips": ["SuperheroAtTheLandfill", "Hilight_04", "Hilight_05", "Hilight_01"]},
    ],
}


def load_config(folder):
    f = folder / "montage.json"
    if not f.exists():
        cfg = dict(DEFAULT_CONFIG)
        f.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        log(f"Created {f.name} with default recipes - edit it to change hooks/clips.")
        return cfg
    cfg = json.loads(f.read_text(encoding="utf-8"))
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, v)
    return cfg


def find_clip(folder, ref, vids):
    name, _, rng = ref.partition(":")
    hits = [p for p in vids if name.lower() in p.name.lower()]
    if not hits:
        raise RuntimeError(f"No clip matches '{name}'")
    p = hits[0]
    d = duration(p)
    a, b = 0.0, d
    if rng:
        x, _, y = rng.partition("-")
        a = float(x or 0)
        b = min(d, float(y)) if y else d
    return p, a, b


# ----------------------------------------------------------------- render
def make_ass(path, hook, cfg, body, total):
    hdr = "\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        "Style: Hook,Impact,74,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,0,0,0,0,100,100,1,0,3,14,0,5,60,60,0,1",
        "Style: Banner,Impact,66,&H00FFFFFF,&H00FFFFFF,&H00382B1B,&H00382B1B,0,0,0,0,100,100,3,0,3,18,0,5,60,60,0,1",
        "Style: End,Impact,92,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,2,0,1,7,3,5,60,60,0,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", ""])
    ev = []
    hook = clean(hook)
    if hook:
        ev.append(f"Dialogue: 3,{ass_time(0)},{ass_time(min(3.8, body))},Hook,,0,0,0,,"
                  f"{{\\pos(540,500)\\fscx70\\fscy70\\t(0,120,\\fscx100\\fscy100)}}{hook}\n")
    ev.append(f"Dialogue: 2,{ass_time(0)},{ass_time(body)},Banner,,0,0,0,,{{\\pos(540,1640)}}{clean(cfg['banner'])}\n")
    ev.append(f"Dialogue: 4,{ass_time(body)},{ass_time(total)},End,,0,0,0,,"
              "{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H000000&\\1a&H50&\\p1}m 0 0 l 1080 0 1080 1920 0 1920{\\p0}\n")
    ev.append(f"Dialogue: 6,{ass_time(body)},{ass_time(total)},End,,0,0,0,,"
              f"{{\\pos(540,1230)\\fad(150,0)}}{clean(cfg['end_line1'])}\\N"
              f"{{\\fs62\\c&H3DE6FF&}}{clean(cfg['end_line2'])}\n")
    Path(path).write_text(hdr + "".join(ev), encoding="utf-8")


def make_video(folder, cfg, recipe, vids, music, logo, out_dir, work, idx):
    parts = [find_clip(folder, r, vids) for r in recipe["clips"]]
    body = sum(b - a for _, a, b in parts)
    total = body + END_LEN
    name = re.sub(r"[^\w\-]+", "_", recipe.get("name") or f"montage_{idx:02d}").strip("_")

    # pass 1: join the clips (16:9), hold the last frame for the end card
    base = work / f"{name}_base.mp4"
    ins, fc = [], []
    for k, (p, a, b) in enumerate(parts):
        ins += ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(p)]
        fc.append(f"[{k}:v]fps={FPS},scale=1920:1080:force_original_aspect_ratio=increase,"
                  f"crop=1920:1080,setsar=1,setpts=PTS-STARTPTS[v{k}]")
    fc.append("".join(f"[v{k}]" for k in range(len(parts))) +
              f"concat=n={len(parts)}:v=1:a=0,tpad=stop_mode=clone:stop_duration={END_LEN}[v]")
    run(["ffmpeg", "-y", "-loglevel", "error", *ins, "-filter_complex", ";".join(fc), "-map", "[v]",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(base)])

    # pass 2: vertical layout + logo + texts + music
    ass = work / f"{name}.ass"
    make_ass(ass, recipe.get("hook", ""), cfg, body, total)
    inputs = ["-i", str(base)]
    fc = (f"[0:v]split=2[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
          f"boxblur=25:2,eq=brightness=-0.08[bg];[b]scale=1404:-2,crop={W}:ih[fg];"
          f"[bg][fg]overlay=(W-w)/2:(H-h)/2[v1]")
    last = "v1"
    if logo:
        inputs += ["-loop", "1", "-i", str(logo)]
        fc += (f";[1:v]format=rgba,split=2[la][lb];[la]scale=520:-1[l1];[lb]scale=860:-1[l2];"
               f"[v1][l1]overlay=(W-w)/2:70:enable='lt(t,{body:.2f})'[v2];"
               f"[v2][l2]overlay=(W-w)/2:560:enable='gte(t,{body:.2f})'[v3]")
        last = "v3"
    fc += f";[{last}]ass={ass.name}[v]"
    if music:
        mi = inputs.count("-i")
        inputs += ["-i", str(music)]
        mlen = duration(music)
        start = 0.0 if mlen <= total + 1 else random.uniform(0, min(4.0, mlen - total - 1))
        fc += (f";[{mi}:a]atrim=start={start:.2f}:duration={total:.2f},asetpts=PTS-STARTPTS,"
               f"afade=t=in:d=0.3,afade=t=out:st={max(0, total - 1.4):.2f}:d=1.4[a]")
    out = out_dir / f"{idx:02d}_{name}.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", fc, "-map", "[v]"]
    if music:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-movflags", "+faststart", out.name]
    subprocess.run(cmd, cwd=work, check=True)
    (work / out.name).replace(out)
    hook = clean(recipe.get("hook", ""))
    txt = [f"TITLE: {hook} | Flip Master" if hook else "TITLE: Flip Master",
           f"CAPTION: {cfg['caption']} {cfg['hashtags']}", "", "REMINDERS:"] + \
          [f"- {r}" for r in cfg["reminders"]] + ["", "CLIPS USED: " + ", ".join(p.name for p, _, _ in parts)]
    out.with_suffix(".txt").write_text("\n".join(txt), encoding="utf-8")
    log(f"  -> {out.name}  ({total:.1f}s)")
    return out


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: python montage.py <folder>")
    folder = Path(sys.argv[1].strip('"')).resolve()
    if not folder.is_dir():
        sys.exit(f"Folder not found: {folder}")
    cfg = load_config(folder)
    vids = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm")
                  and "trailer" not in p.name.lower() and "_ui_" not in p.name.lower()
                  and not re.fullmatch(r"[0-9a-f\-]{36}\.mp4", p.name.lower()))
    if not vids:
        sys.exit("No gameplay clips found.")
    music = folder / cfg["music"] if cfg.get("music") else next(
        (p for p in folder.iterdir() if p.suffix.lower() in (".wav", ".mp3", ".m4a", ".ogg")), None)
    work = folder / "_work"
    work.mkdir(exist_ok=True)
    logo = prepare_logo(folder, cfg)
    log(f"{len(vids)} clips | music: {music.name if music else 'none'} | logo: {'yes' if logo else 'no'}")
    out_dir = folder / "out"
    out_dir.mkdir(exist_ok=True)
    if "--auto" in sys.argv:                       # --auto N: N NEW random videos (campaign program)
        import random
        from datetime import datetime
        k = sys.argv.index("--auto")
        n = int(sys.argv[k + 1]) if len(sys.argv) > k + 1 and sys.argv[k + 1].isdigit() else 2
        hooks = [v.get("hook") for v in cfg["videos"] if v.get("hook")] + [
            "Wait for the landing", "This should NOT have worked", "Rate this flip 1-10",
            "Physics said no", "He tried it anyway", "Watch till the end"]
        names = [p.stem for p in vids]
        stamp = datetime.now().strftime("%m%d_%H%M")
        cfg["videos"] = [{"name": f"auto_{stamp}_{i}", "hook": random.choice(hooks),
                          "clips": random.sample(names, min(3, len(names)))} for i in range(1, n + 1)]
        os.environ["MONTAGE_NO_OPEN"] = "1"
    made = 0
    for i, rec in enumerate(cfg["videos"], 1):
        log(f"Video {i}/{len(cfg['videos'])}: {rec.get('hook', '')}")
        try:
            make_video(folder, cfg, rec, vids, music, logo, out_dir, work, i)
            made += 1
        except Exception as e:
            log(f"  failed: {str(e)[:300]}")
    log(f"Done! {made} video(s) in {out_dir}")
    if os.name == "nt" and made and not os.environ.get("MONTAGE_NO_OPEN"):
        os.startfile(out_dir)


if __name__ == "__main__":
    main()
