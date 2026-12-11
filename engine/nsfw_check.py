"""
NSFW (nudity) checker - video theke proti 1 second e ekta chobi niye NudeNet (free, offline, CPU) diye dekhe
naked body / sex scene ache kina. Thakle oi clip KOKHONO post hobe na (hits.py eta use kore).

Usage: python nsfw_check.py <video.mp4 ba folder>     (shudhu report dey, kichu sorai na)
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BAD = {"FEMALE_BREAST_EXPOSED", "FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED",
       "BUTTOCKS_EXPOSED", "ANUS_EXPOSED"}
_det = None


def detector():
    global _det
    if _det is None:
        from nudenet import NudeDetector
        _det = NudeDetector()
    return _det


def scan(video, every=0.5, thr=0.35, boxes=None):
    """Seconds where a naked body shows (sampled every `every` s). Returns (bad_times, worst, label).
    boxes (a dict) -> also filled: 'bad' = nude boxes, 'face' = face boxes, as fractions (x0, y0, x1, y1)."""
    tmp = Path(tempfile.mkdtemp(prefix="nsfw_"))
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps=1/{every},scale=640:-2",
                        str(tmp / "f_%05d.jpg")], check=False)
        bad, worst, label = [], 0.0, ""
        size = None
        for i, f in enumerate(sorted(tmp.glob("*.jpg"))):
            best, lab = 0.0, ""
            dets = detector().detect(str(f))
            if boxes is not None and size is None:
                try:
                    from PIL import Image
                    size = Image.open(f).size
                except Exception:
                    size = (640, 1138)
            for d in dets:
                if d.get("class") in BAD and d.get("score", 0) > best:
                    best, lab = d["score"], d["class"]
                if boxes is not None and d.get("box") and d.get("score", 0) >= thr:
                    x, y, w, h = d["box"]
                    fr = (x / size[0], y / size[1], (x + w) / size[0], (y + h) / size[1])
                    if d.get("class") in BAD:
                        boxes.setdefault("bad", []).append(fr)
                    elif str(d.get("class", "")).startswith("FACE_"):
                        boxes.setdefault("face", []).append(fr)
            if best >= thr:
                bad.append(i * every)
                if best > worst:
                    worst, label = best, lab
        return bad, worst, label
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def blur_band(boxes):
    """Part of the picture to blur: a full-width band around the nudity (game characters move sideways),
    kept BELOW the streamer's face when the face sits above it (facecam on top, gameplay below).
    Returns (y0, y1) as fractions, or None = blur the whole picture."""
    bad = boxes.get("bad") or []
    if not bad:
        return None
    y0 = min(b[1] for b in bad) - 0.08
    y1 = max(b[3] for b in bad) + 0.08
    faces = [f for f in boxes.get("face", []) if f[3] <= min(b[1] for b in bad)]   # faces fully above nudity
    if faces:
        y0 = max(y0, max(f[3] for f in faces) + 0.01)    # never cover the face (the reaction sells the clip)
    y0, y1 = max(0.0, y0), min(1.0, y1)
    if y1 - y0 < 0.1 or y1 - y0 > 0.95:
        return None
    return y0, y1


def blur_nudity(video, every=0.5, pad=1.0, max_part=0.5):
    """Blur ONLY the gameplay part where nudity shows (+-pad seconds), the streamer's face stays sharp.
    If that is not enough, the whole picture is blurred. Returns 'clean' / 'blurred' / 'drop'.
    'drop' = most of the clip is nudity, or it still shows after blurring."""
    boxes = {}
    bad, worst, label = scan(video, every, boxes=boxes)
    if not bad:
        return "clean", 0.0, ""
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                    str(video)], capture_output=True, text=True).stdout.strip() or 0)
    except Exception:
        dur = 0
    spans = []
    for t in bad:                                    # merge close hits into spans
        a, b = max(0.0, t - pad), t + every + pad
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    covered = sum(b - a for a, b in spans)
    if dur and covered > dur * max_part:
        return "drop", worst, label
    en = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in spans)
    out = Path(video).with_name(Path(video).stem + "_blur.mp4")
    blur = "boxblur=luma_radius=60:luma_power=3:chroma_radius=30"
    band = blur_band(boxes)
    tries = []
    if band:                                          # 1st: only the gameplay band, face untouched
        y0, y1 = band
        tries.append(("-filter_complex",
                      f"[0:v]split[a][b];[b]crop=iw:trunc(ih*{y1 - y0:.4f}/2)*2:0:trunc(ih*{y0:.4f}/2)*2,{blur}[bl];"
                      f"[a][bl]overlay=0:trunc(H*{y0:.4f}/2)*2:enable='{en}'"))
    tries.append(("-vf", f"{blur}:enable='{en}'"))   # fallback: whole picture (old way)
    for flag, filt in tries:
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), flag, filt,
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "copy", str(out)])
        if r.returncode != 0 or not out.exists():
            continue
        still, _, _ = scan(out, every)               # double-check the blurred version
        if not still:
            os.replace(out, video)
            return "blurred", worst, label
        out.unlink(missing_ok=True)
    return "drop", worst, label


def check(video, every=1.0, thr=0.35):
    """Returns (is_nsfw, worst_score, hit_frames, label)."""
    tmp = Path(tempfile.mkdtemp(prefix="nsfw_"))
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps=1/{every},scale=640:-2",
                        str(tmp / "f_%04d.jpg")], check=False)
        frames = sorted(tmp.glob("*.jpg"))
        hits, worst, label = 0, 0.0, ""
        for f in frames:
            best = 0.0
            for d in detector().detect(str(f)):
                if d.get("class") in BAD and d.get("score", 0) > best:
                    best, lab = d["score"], d["class"]
            if best >= thr:
                hits += 1
                if best > worst:
                    worst, label = best, lab
        bad = hits >= 2 or worst >= 0.5          # strict: one clear frame is enough
        return bad, worst, hits, label
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("ready")
    vids = [target] if target.is_file() else sorted(target.rglob("*.mp4"))
    for v in vids:
        bad, worst, hits, label = check(v)
        print(f"{'NSFW!!' if bad else 'ok    '}  {worst:.2f} {hits:3d}fr {label:26}  {v}", flush=True)
