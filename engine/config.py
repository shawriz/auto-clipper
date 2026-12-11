"""
v2 config: the user edits ONLY settings.json + campaigns.json (in the main folder).
build() writes the files the engines read (data/kit_config.json, data/cr_config.json, data/streamers.json).
The app calls build() at start and before every run, so the engines always follow the new rules.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def _load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def settings():
    return _load("settings.json")


def campaigns():
    return _load("campaigns.json")


def creators(active_only=True):
    c = campaigns()
    off = {x["name"] for x in c["campaigns"] if x.get("off")}
    return [x for x in c["creators"] if not (active_only and (x.get("off") or x.get("campaign") in off))]


def creator(key):
    return next((x for x in campaigns()["creators"] if x["key"] == key), None)


def build():
    s, c = settings(), campaigns()
    DATA.mkdir(exist_ok=True)
    camps = c["campaigns"]
    crs = c["creators"]
    promo_folders = {x["promo"]: x["name"] for x in camps if x.get("promo") and not x.get("off")}
    swap = {}
    for x in crs:
        swap.update(x.get("meta_swap") or {})
    kit = {
        "gap_minutes": s.get("general_gap_minutes", 10),
        "youtube_start_after": 15, "meta_start_after": 30,
        "sources": ["ready", "promos/flipmaster/out", "promos/nilo/out"],
        # only promos get the 'paid partnership' label (Meta bot skips a video if that switch is missing)
        "campaign_folders": {k: v for k, v in promo_folders.items()
                             if next((x for x in camps if x["name"] == v), {}).get("paid_label")},
        "instagram_only": [x["name"] for x in camps if x.get("instagram_only") and not x.get("off")],
        "post_hours_bd": s.get("post_hours_bd", [19, 11]),
        "campaign_hours_bd": s.get("campaign_hours_bd", [19, 23]),
        "general_start_after": s.get("general_start_after_minutes", 30),
        "priority": [x["key"] for x in crs] + list(promo_folders),
        "comments": {promo_folders["nilo"]: {"text": "Made with Nilo (nilo.io) - you can try it for free 👇",
                                             "pin": True, "on": ["youtube", "instagram"]}} if "nilo" in promo_folders else {},
        "hold": [],
        "campaign": {"gap_minutes": s.get("campaign_gap_minutes", 30), "max_posts": 99},
        "general": {"per_round": s.get("general_per_round", 12), "gap_minutes": s.get("general_gap_minutes", 10)},
        "meta_best_per_round": 99, "meta_same_time": True,
        "meta_swap": swap,
    }
    for k in ("youtube_channel_id", "youtube_handle", "meta_asset_id", "meta_page_name", "meta_business_id",
              "meta_enabled", "instagram_enabled", "meta_all", "meta_per_2h", "meta_max_per_run",
              "clip_len", "clip_lang", "ai_model"):
        if k in s:
            kit[k] = s[k]
    cr = {"youtube": f"https://www.youtube.com/{s.get('youtube_handle', '')}", "instagram": s.get("instagram", ""),
          "days": 7, "how_many_recent": 40, "campaigns": {}}
    for x in camps:
        folders = [y["key"] for y in crs if y.get("campaign") == x["name"]] + ([x["promo"]] if x.get("promo") else [])
        e = {"url": x["url"], "keywords": [] if x.get("off") else list(x.get("keywords", [])), "folders": folders}
        if x.get("off"):
            e["off"] = True
        cr["campaigns"][x["name"]] = e
    st = {}
    for x in crs:
        st[x["key"]] = {"facecam": x.get("facecam", "auto"), "facecam_pick": x.get("facecam_pick", "biggest"),
                        "overlay": x.get("overlay") or "none", "caption": x["caption"], "hashtags": x["hashtags"]}
        if x.get("no_links"):
            st[x["key"]]["no_links"] = True
    for g in c.get("general", []):
        st.setdefault(g.lower(), {"facecam": "auto"})
    for name, obj in (("kit_config.json", kit), ("cr_config.json", cr), ("streamers.json", st)):
        (DATA / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    (DATA / "README.txt").write_text("AUTO banano file (settings.json + campaigns.json theke). Edit korben na.\n",
                                     encoding="utf-8")
    return kit, cr, st


if __name__ == "__main__":
    k, r, s = build()
    print("config ok:", len(r["campaigns"]), "campaigns,", len(s), "streamers")
