<p align="center"><img src="assets/banner.svg" width="100%" alt="Auto Clipper banner"></p>

<h1 align="center">🎬 Auto Clipper</h1>

<p align="center"><b>A one-click desktop tool that turns long Twitch / YouTube streams into short vertical clips — downloads, transcribes, lets an AI pick the best moments, cuts them with the facecam on top, checks them and gives you a ready-to-post kit.</b></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white">
  <img src="https://img.shields.io/badge/Whisper-faster--whisper-412991">
  <img src="https://img.shields.io/badge/yt--dlp-downloads-red">
  <img src="https://img.shields.io/badge/FFmpeg-cutting-007808?logo=ffmpeg&logoColor=white">
  <img src="https://img.shields.io/badge/LLM-LM%20Studio%20(local)-black">
  <img src="https://img.shields.io/badge/GUI-tkinter-ffcc00">
  <img src="https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows&logoColor=white">
</p>

---

## ✨ What it does

| Step | What happens |
|---|---|
| 📥 **Find & download** | Picks new videos from the streamers/campaigns you set, downloads up to 3 in parallel with `yt-dlp` |
| 📝 **Transcribe** | `faster-whisper` makes a timed English transcript (GPU if available) |
| 🧠 **AI highlight picking** | A local LLM (LM Studio, e.g. Llama 3.1 8B) reads the transcript in chunks and picks the funniest / most viral moments with a hook title |
| ✂️ **Smart cutting** | Crops 9:16 with the **streamer's facecam stacked on top** (detects the biggest cam), adds overlay / logo |
| 🛡️ **Safety check** | `NudeNet` blurs or drops unsafe frames |
| 👀 **Review step** | Every clip goes to `review/` as an 8-frame contact sheet; approve, reject (with a reason) or re-cut |
| 🏆 **Extras** | Ranking videos ("Top 5 moments of …"), promo montages, posting kit with titles & captions |

## 🖥️ How to use

```text
1. SETUP.bat        (first time only — installs everything)
2. Copy settings.example.json  -> settings.json   and fill in your channel names
   Copy campaigns.example.json -> campaigns.json  and add your streamers/campaigns
3. START.bat        -> opens the app window
```

Buttons in the app: **🎬 CAMPAIGN clip**, **🎮 GENERAL clip**, **🏆 RANKING**, **📣 PROMOS**, **⛔ STOP**.

**Folders the app creates:** `review/` → `ready/` → `to_post/`, plus `rejected/` (with reasons) and `logs/`.

## 🧩 Main modules (`engine/`)

| File | Job |
|---|---|
| `app.py` | Desktop GUI (tkinter) |
| `make_clips.py` · `sources.py` | Plans which videos to clip, runs the pipeline |
| `clipper.py` | Download → transcribe → LLM highlights → cut → overlay |
| `hits.py` · `ranking.py` | AI moment scoring and "top moments" ranking videos |
| `montage.py` · `promo_maker.py` · `brand.py` | Montages, promos, logos / overlays |
| `nsfw_check.py` | NudeNet safety filter |
| `review.py` | Contact sheets + approve / reject / re-cut commands |
| `posting_kit.py` | Titles, captions and hashtags for each clip |
| `gpu.py` | GPU detection, LM Studio model loading |
| `config.py` | Builds all runtime config from `settings.json` + `campaigns.json` |

## ⚙️ Requirements

Windows 10/11 · Python 3.10+ · FFmpeg · [LM Studio](https://lmstudio.ai) with a small instruct model · an NVIDIA GPU helps (works on a GTX 1050 Ti).

```bash
pip install -r engine/requirements.txt
```

## ⚠️ Note

The auto-upload / auto-comment part (YouTube, Facebook, Instagram) is kept private and is **not** in this repo — this public version makes the clips and the posting kit, and you upload them yourself.


Only clip creators who allow it (for example official clipping campaigns), and follow each platform's rules. Your own `settings.json`, `campaigns.json`, cookies and downloaded videos are git-ignored.

---
<p align="center">Made by <a href="https://github.com/shawriz">Shawan Ahmed Rizve</a> 🇧🇩</p>
