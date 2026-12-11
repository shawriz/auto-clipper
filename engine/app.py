"""
CLIPPING v2 - main window (START.bat).
  Clip lane (one at a time):  CAMPAIGN clip | GENERAL clip | RANKING | PROMOS     -> clips go to review\\
  Upload lane (one at a time): POST reviewed (YouTube -> Meta, same videos, US hours 19:00-11:00 BD) | Meta baki
  WATCH (background): every campaign video is submitted to Content Rewards when it goes live.
Nothing is posted before it is checked: after clipping, tell Claude "review koro".
"""
import json
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tkinter import messagebox, scrolledtext, simpledialog

ENG = Path(__file__).resolve().parent
ROOT = ENG.parent
sys.path.insert(0, str(ENG))
import config  # noqa: E402

NOISE = re.compile(r"\[h264|\[vist#|\[hevc|Opening 'https|Last message repeated|error while decoding|no frame!|"
                   r"reference count|cabac_init|co located|illegal modification|chroma_log2|Missing reference|"
                   r"\[https @|\[in#0|\[download\]\s+\d|Deprecated Feature|global net_impl")
BG, CARD, FG, MUTED = "#0f1115", "#171a21", "#e9ecf1", "#a7afbd"
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class Stop(Exception):
    pass


class App:
    def __init__(self):
        config.build()
        for d in ("review", "ready", "to_post", "rejected", "jobs", "logs", "data"):
            (ROOT / d).mkdir(exist_ok=True)
        self.root = tk.Tk()
        self.root.title("Clipping v2 - Clutch Cuts TV")
        self.root.geometry("980x700")
        self.root.minsize(520, 480)
        self.root.configure(bg=BG)
        self.q = queue.Queue()
        self.lanes = {"clip": None, "up": None}          # running Popen per lane
        self.busy = {"clip": False, "up": False}
        self.stop_flag = {"clip": False, "up": False}
        self.watch = None
        self._ui()
        self.root.after(200, self.pump)
        self.root.after(1000, self.tick)
        self.root.after(5000, self.auto_watch)
        self.log("Clipping v2 ready. 1) clip banao  2) Claude ke bolo 'review koro'  3) POST reviewed.")

    # ------------------------------------------------------------------ UI
    def _ui(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=12, pady=(10, 4))
        self.clock = tk.Label(top, bg=BG, fg=FG, font=("Segoe UI", 11, "bold"))
        self.clock.pack(side="left")
        self.counts = tk.Label(top, bg=BG, fg="#7cf29a", font=("Segoe UI", 10))
        self.counts.pack(side="right")

        def row(title):
            f = tk.Frame(self.root, bg=CARD)
            f.pack(fill="x", padx=12, pady=4)
            tk.Label(f, text=title, bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", padx=8, pady=(4, 0))
            b = tk.Frame(f, bg=CARD)
            b.pack(fill="x", padx=6, pady=6)
            return b

        def btn(parent, text, color, cmd):
            x = tk.Button(parent, text=text, bg=color, fg="white", activebackground=color, relief="flat",
                          font=("Segoe UI", 10, "bold"), padx=10, pady=6, command=cmd)
            x.pack(side="left", padx=4, pady=2)
            return x
        r1 = row("1) CLIP BANAO  (ekta kaj ek bare - clip gula review\\ e jabe)")
        self.clip_btns = [
            btn(r1, "🎬 CAMPAIGN clip", "#7c3aed", self.campaign),
            btn(r1, "🎮 GENERAL clip", "#0e7490", self.general),
            btn(r1, "🏆 RANKING", "#b45309", self.ranking),
            btn(r1, "📣 PROMOS (Nilo / Flip Master)", "#4d7c0f", self.promos),
        ]
        r2 = row("2) Claude ke bolo 'review koro'   3) POST  (YouTube -> Meta, US time e live)")
        btn(r2, "✅ POST reviewed", "#b91c1c", lambda: self.start("up", self.post))
        btn(r2, "📘 Meta baki", "#1d4ed8", lambda: self.start("up", self.meta_left))
        btn(r2, "👁 WATCH chalu", "#374151", self.watch_now)
        btn(r2, "⛔ STOP", "#111827", self.stop)
        self.status = tk.Label(self.root, text="", bg=BG, fg="#ffcf6e", font=("Segoe UI", 10), anchor="w")
        self.status.pack(fill="x", padx=14)
        self.box = scrolledtext.ScrolledText(self.root, bg="#0b0d11", fg=FG, insertbackground=FG,
                                             font=("Consolas", 9), relief="flat")
        self.box.pack(fill="both", expand=True, padx=12, pady=(4, 12))

    def log(self, m):
        self.q.put(f"{datetime.now():%I:%M %p}  {m}")

    def pump(self):
        try:
            while True:
                m = self.q.get_nowait()
                self.box.insert("end", m + "\n")
                self.box.see("end")
                with open(ROOT / "logs" / f"app_{datetime.now():%Y-%m-%d}.txt", "a", encoding="utf-8") as fh:
                    fh.write(m + "\n")
        except queue.Empty:
            pass
        self.root.after(200, self.pump)

    def tick(self):
        bd = datetime.now()
        us = datetime.now(timezone.utc) - timedelta(hours=5)
        a, b = config.settings().get("post_hours_bd", [19, 11])
        live = (bd.hour >= a or bd.hour < b) if a > b else (a <= bd.hour < b)
        self.clock.config(text=f"BD {bd:%I:%M %p}   |   US East {us:%I:%M %p}   |   "
                               + ("post live hobe EKHON" if live else f"post live hobe {a}:00 BD theke"))
        n_rev = len([p for p in (ROOT / "review").rglob("*_SHORT.mp4") if "_sheets" not in p.parts])
        n_ready = len(list((ROOT / "ready").rglob("*.mp4")))
        self.counts.config(text=f"review e: {n_rev}   |   post er jonno ready: {n_ready}")
        busy = [k for k, v in self.busy.items() if v]
        self.status.config(text=("Cholche: " + ", ".join({"clip": "CLIP", "up": "UPLOAD"}[k] for k in busy)) if busy else "")
        for x in self.clip_btns:
            x.config(state="disabled" if self.busy["clip"] else "normal")
        self.root.after(1000, self.tick)

    # ------------------------------------------------------------------ running things
    def start(self, lane, fn, *args):
        if self.busy[lane]:
            messagebox.showinfo("Cholche", "Ei line e ekta kaj already cholche. Shesh hok ba STOP chapo.")
            return
        self.busy[lane] = True
        self.stop_flag[lane] = False
        flag = ROOT / "data" / "uploading.flag"

        def go():
            try:
                if lane == "up":
                    flag.write_text(datetime.now().isoformat(), encoding="utf-8")
                config.build()
                fn(*args)
            except Stop:
                self.log("STOP kora holo.")
            except Exception as e:
                self.log(f"!! somossa: {e}")
            finally:
                self.busy[lane] = False
                if lane == "up":
                    try:
                        flag.unlink()
                    except Exception:
                        pass
        t = threading.Thread(target=go, daemon=True)
        t.lane = lane
        t.start()

    def run(self, *args, lane=None):
        lane = lane or getattr(threading.current_thread(), "lane", "clip")
        if self.stop_flag[lane]:
            raise Stop()
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", CLIPPER_NO_OPEN="1",
                   AIO_QUIET="1", AIO_RUNNING="1", PYTHONPATH=str(ENG))
        pr = subprocess.Popen([sys.executable, *[str(a) for a in args]], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                              errors="replace", creationflags=FLAGS)
        self.lanes[lane] = pr
        tag = "[UPLOAD] " if lane == "up" else ""
        for line in pr.stdout:
            line = line.rstrip()
            if line and not NOISE.search(line):
                self.log(tag + line)
        rc = pr.wait()
        self.lanes[lane] = None
        if self.stop_flag[lane]:
            raise Stop()
        return rc

    def eng(self, name, *args):
        return self.run(str(ENG / name), *args)

    def stop(self):
        for lane in ("clip", "up"):
            self.stop_flag[lane] = True
            pr = self.lanes.get(lane)
            if pr and pr.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pr.pid)], capture_output=True)
        self.log("STOP: cholti kaj bondho korchi (WATCH chalu thakbe).")

    def browser(self):
        import botbrowser
        if botbrowser.alive():
            return True
        self.log("Bot browser kholchi ...")
        subprocess.run(["cmd", "/c", str(ENG / "start_bot_browser.bat")], cwd=ROOT, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600, creationflags=FLAGS)
        for _ in range(30):
            if botbrowser.alive():
                return True
            threading.Event().wait(2)
        self.log("!! Bot browser khulche na - engine\\start_bot_browser.bat nije chalao.")
        return False

    # ------------------------------------------------------------------ 1) clip
    def ask_size(self, title):
        sizes = config.settings().get("run_sizes", {"30 min": 2, "60 min": 4})
        keys = list(sizes)
        ans = simpledialog.askstring(title, "Kototuku?\n" + "\n".join(f"{i + 1} = {k} -> proti jon {sizes[k]} ta clip"
                                                                       for i, k in enumerate(keys))
                                     + "\n\n(Enter = 1)", parent=self.root)
        if ans is None:
            return None
        i = int(ans) - 1 if ans.strip().isdigit() and 0 < int(ans) <= len(keys) else 0
        return sizes[keys[i]]

    def campaign(self):
        per = self.ask_size("CAMPAIGN clip")
        if per:
            self.start("clip", self._campaign, per)

    def _campaign(self, per):
        if self.browser():
            self.log("Campaign limit check (Content Rewards) ...")
            self.eng("cr_bot.py", "--limits")
        self.log(f"CAMPAIGN: proti creator {per} ta (+1 extra bachai er jonno) ...")
        self.eng("make_clips.py", "campaign", "--per", per)
        self.done_clipping()

    def general(self):
        self.start("clip", self._general)

    def _general(self):
        self.log("GENERAL: GTA 6 streamer der shesh stream theke clip ...")
        self.eng("make_clips.py", "general", "--per", 3)
        self.done_clipping()

    def ranking(self):
        s = simpledialog.askstring(
            "RANKING", "Streamer (Twitch nam, YouTube @handle) ba video link.\n"
            "Onek gula dile koma (,) diye alada koro - ek ek kore sob banabe.\n"
            "Ekoi streamer Twitch+YouTube milate | dao, jemon kaicenat|@KaiCenat", parent=self.root)
        if s and s.strip():
            self.start("clip", self._ranking, s.strip())

    def _ranking(self, s):
        import re as _re
        jobs = []
        for part in _re.split(r"[,;\n]+", s):
            p = part.strip()
            if not p:
                continue
            m = _re.search(r"(https?://\S*youtube\.com/watch\?\S*?v=[\w-]+)", p)
            if m:
                p = m.group(1).split("&")[0] if "?v=" in m.group(1) else m.group(1)
            jobs.append(p)
        for i, j in enumerate(jobs, 1):
            if self.stop_flag.get("clip"):
                break
            self.log(f"RANKING {i}/{len(jobs)}: {j}")
            self.eng("ranking.py", j, "-n", 5)
        self.done_clipping()

    def promos(self):
        self.start("clip", self._promos)

    def _promos(self):
        if self.browser():
            self.eng("cr_bot.py", "--limits")
        full = self.limited()
        n = 2
        nilo, fm = ROOT / "promos" / "nilo", ROOT / "promos" / "flipmaster"
        vids = lambda d: [p for p in d.glob("*") if p.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm")]
        if any("nilo" in x.lower() for x in full):
            self.log("Nilo: clip limit full - bad.")
        elif vids(nilo):
            self.eng("promo_maker.py", nilo, "--format", "random", "--game", "video", "-n", n)
        else:
            self.log("Nilo: promos\\nilo e campaign er footage rakho (mp4).")
        if any("flip" in x.lower() for x in full):
            self.log("Flip Master: clip limit full - bad.")
        elif vids(fm):
            self.eng("montage.py", fm, "--auto", n)
        else:
            self.log("Flip Master: promos\\flipmaster e gameplay clip rakho (mp4).")
        self.log("PROMOS shesh: egula promos\\*\\out e, POST reviewed chaple jabe.")

    def limited(self):
        f = ROOT / "data" / "cr_limits.json"
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        return {k for k, v in d.items() if v.get("blocked")}

    def done_clipping(self):
        n = len([p for p in (ROOT / "review").rglob("*_SHORT.mp4") if "_sheets" not in p.parts])
        self.log(f"===== CLIP SHESH. review\\ e {n} ta. Ekhon Claude ke bolo: 'review koro' =====")
        self.root.after(0, lambda: messagebox.showinfo("Clip shesh", f"review\\ e {n} ta clip.\n\n"
                                                       "Claude ke bolo: 'review koro'.\nTarpor '✅ POST reviewed' chapo."))

    # ------------------------------------------------------------------ 2) post
    def count(self, sub):
        base = ROOT / "ready" / sub
        return len([p for p in base.rglob("*.mp4") if "REVIEWED" in self.txt(p)]) if base.exists() else 0

    @staticmethod
    def txt(p):
        t = p.with_name(re.sub(r"_(SHORT|SPLIT)$", "", p.stem) + ".txt")
        return t.read_text(encoding="utf-8", errors="ignore") if t.exists() else ""

    def kit_folders(self):
        return {d.name for d in (ROOT / "to_post").iterdir() if d.is_dir()}

    def post(self):
        if not self.browser():
            return
        s = config.settings()
        self.eng("cr_bot.py", "--limits")
        self.leftovers()
        jobs = [("campaign", self.count("campaign"), s.get("campaign_gap_minutes", 30), ["--scope=campaign"]),
                ("general", self.count("general"), s.get("general_gap_minutes", 10), ["--scope=general"]),
                ("promos", 99, s.get("campaign_gap_minutes", 30), [])]
        posted = 0
        for name, n, gap, scope in jobs:
            if not n:
                continue
            before = self.kit_folders()
            self.log(f"POST {name.upper()}: kit banachhi ...")
            self.eng("posting_kit.py", *scope, n, f"--gap={gap}", "--no-window")
            new = sorted(self.kit_folders() - before)
            if not new:
                if name != "promos":
                    self.log(f"{name}: post korar moto video nai.")
                continue
            folder = ROOT / "to_post" / new[-1]
            self.log(f"{name}: YouTube e upload ...")
            self.eng("yt_bot.py", folder, "--auto")
            self.eng("yt_bot.py", folder, "--auto")               # 2nd pass: only what failed
            if s.get("meta_enabled"):
                self.log(f"{name}: same video Meta (Facebook + Instagram) e ...")
                self.eng("meta_bot.py", "--auto")
            self.eng("comment_bot.py", "--auto")
            self.record(folder)
            posted += 1
        self.clean()
        self.log("===== POST shesh. Live time e WATCH nije Content Rewards e submit korbe (app khola rakho). =====")
        self.root.after(0, self.auto_watch)

    def leftovers(self):
        """Older to_post folders whose YouTube upload failed -> try YouTube again, then Meta."""
        s = config.settings()
        found = 0
        for d in sorted((ROOT / "to_post").glob("2*")):
            if not d.is_dir():
                continue
            donef = d / "youtube_done.json"
            done = set(json.loads(donef.read_text(encoding="utf-8"))) if donef.exists() else set()
            if any(v.name not in done for v in d.glob("*.mp4")):
                found += 1
                self.log(f"BAKI: {d.name} -> YouTube abar try ...")
                self.eng("yt_bot.py", d, "--auto")
                self.record(d)
        meta_need = False
        for d in (ROOT / "to_post").glob("2*"):
            rd = lambda n: set(json.loads((d / n).read_text(encoding="utf-8"))) if (d / n).exists() else set()
            if any(v.name not in rd("meta_done.json") | rd("meta_skip.json") for v in d.glob("*.mp4")):
                meta_need = True
        if (found or meta_need) and s.get("meta_enabled"):
            self.log("BAKI: Meta (Facebook + Instagram) ...")
            self.eng("meta_bot.py", "--auto")
            self.eng("comment_bot.py", "--auto")

    def meta_left(self):
        if self.browser():
            self.eng("meta_bot.py", "--auto")
            self.eng("comment_bot.py", "--auto")
            self.clean()

    def record(self, folder):
        """logs/uploaded.txt: title, YouTube link, Meta yes/no, source - kept forever."""
        rd = lambda n, d: json.loads((folder / n).read_text(encoding="utf-8")) if (folder / n).exists() else d
        plan, links, mt = rd("plan.json", []), rd("youtube_links.json", {}), set(rd("meta_done.json", []))
        with open(ROOT / "logs" / "uploaded.txt", "a", encoding="utf-8") as fh:
            for x in plan:
                fh.write(f"\n{datetime.now():%d %b %Y %I:%M %p} | {x.get('title', '')}\n"
                         f"  YouTube: {links.get(x['file'], 'HOY NAI')} (live {x.get('youtube', '')[11:16]})\n"
                         f"  Meta: {'ok' if x['file'] in mt else 'HOY NAI'}\n")

    def clean(self):
        """mp4 already on YouTube + Meta -> delete it; job downloads older than 2 days -> delete."""
        import shutil
        meta_on = bool(config.settings().get("meta_enabled"))
        gone = 0
        for d in (ROOT / "to_post").glob("2*"):
            rd = lambda n: set(json.loads((d / n).read_text(encoding="utf-8"))) if (d / n).exists() else set()
            yt, mt = rd("youtube_done.json"), rd("meta_done.json") | rd("meta_skip.json")
            for v in d.glob("*.mp4"):
                if v.name in yt and (not meta_on or v.name in mt):
                    try:
                        v.unlink()
                        gone += 1
                    except Exception:
                        pass
        old = datetime.now() - timedelta(days=2)
        for j in (ROOT / "jobs").iterdir():
            if j.is_dir() and datetime.fromtimestamp(j.stat().st_mtime) < old:
                shutil.rmtree(j, ignore_errors=True)
        if gone:
            self.log(f"Upload hoye jaoa {gone} ta mp4 muchlam.")

    # ------------------------------------------------------------------ WATCH
    def watch_now(self):
        threading.Thread(target=lambda: (self.browser(), self.root.after(0, lambda: self.auto_watch(force=True))),
                         daemon=True).start()

    def auto_watch(self, force=False):
        try:
            alive = self.watch is not None and self.watch.poll() is None
            if not alive and (force or self.pending()):
                import botbrowser
                if botbrowser.alive():
                    if os.name == "nt":             # only ONE watch: kill watchers left by older app windows
                        subprocess.run(["powershell", "-NoProfile", "-Command",
                                        "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*cr_bot.py*--watch*' }"
                                        " | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                                       capture_output=True, timeout=60, creationflags=FLAGS)
                    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", AIO_RUNNING="1",
                               AIO_QUIET="1", PYTHONPATH=str(ENG))
                    out = open(ROOT / "logs" / "watch_log.txt", "a", encoding="utf-8")
                    self.watch = subprocess.Popen([sys.executable, str(ENG / "cr_bot.py"), "--watch"], cwd=ROOT,
                                                  env=env, stdout=out, stderr=subprocess.STDOUT,
                                                  stdin=subprocess.DEVNULL, creationflags=FLAGS)
                    self.log("WATCH chalu (background): campaign video live holei submit. Log: logs\\watch_log.txt")
        except Exception as e:
            self.log(f"WATCH somossa: {str(e)[:80]}")
        if not force:
            self.root.after(60000, self.auto_watch)

    def pending(self):
        """A campaign video (any keyword from campaigns.json) that goes live soon or went live < 25 min ago."""
        now = datetime.now()
        cr = json.loads((ROOT / "data" / "cr_config.json").read_text(encoding="utf-8"))
        kws = [k.lower() for c in cr["campaigns"].values() if not c.get("off") for k in c.get("keywords", []) if k]
        for d in (ROOT / "to_post").glob("2*"):
            p = d / "plan.json"
            if p.exists():
                for x in json.loads(p.read_text(encoding="utf-8")):
                    if x.get("campaign") or any(k in (x.get("desc", "") + x.get("ig", "")).lower() for k in kws):
                        t = datetime.fromisoformat(x["youtube"])
                        if t > now - timedelta(minutes=25):
                            return True
        return False

    def mainloop(self):
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.mainloop()

    def close(self):
        if any(self.busy.values()) and not messagebox.askyesno("Bondho?", "Kaj cholche. Tao bondho korbo?"):
            return
        self.stop()
        if self.watch is not None and self.watch.poll() is None:   # closing the app also stops its WATCH
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.watch.pid)], capture_output=True)
        try:
            (ROOT / "data" / "uploading.flag").unlink()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    App().mainloop()
