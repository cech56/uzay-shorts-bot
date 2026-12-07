"""Instagram için saatlik çalışma: o saatin videosunu üretir ve Reels olarak yayınlar.

Instagram API ileri tarihli Reels zamanlamayı desteklemediği için bot her saat başı çalışır.
Video, YouTube'daki aynı saatin videosuyla birebir aynıdır (aynı tohumdan üretilir), depolamaya gerek kalmaz.

    python ig_hourly.py              # şu anki saatin videosu
    python ig_hourly.py --dry-run    # üretir, yüklemez
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import yaml

from bot import instagram, world
from run_daily import build_one

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(ROOT, "state", "instagram.json")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--hour", type=int, default=None)
    a = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    tz = ZoneInfo(cfg["timezone"])
    now = datetime.now(tz)
    # GitHub zamanlayıcısı birkaç dakika gecikebilir: :50'den sonra tetiklenirse bir sonraki saati say
    hour = a.hour if a.hour is not None else (now.hour + (1 if now.minute >= 50 else 0)) % 24
    day = now.date()
    state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {"posts": []}
    if any(p["date"] == day.isoformat() and p["hour"] == hour for p in state["posts"]):
        print(f"{day} {hour:02d}:00 zaten Instagram'da paylaşılmış.")
        return
    if hour not in cfg["hours"]:
        print("Bu saat yayın saatleri listesinde değil.")
        return
    w = next(x for x in world.plan_day(day, cfg["language"], 24, music=cfg.get("music", "fun"), style=cfg.get("style", "adventure"))
             if x["hour"] == hour)
    meta = world.metadata(w)
    out = os.path.join(ROOT, "out", "ig")
    os.makedirs(out, exist_ok=True)
    res = build_one((w, out))
    title = meta["title"].replace(" #shorts", "")
    tags = "#uzay #galaksi #evren #lumo #nova #animasyon #reels #keşfet" if cfg["language"] == "tr" else "#space #galaxy #universe #lumo #nova #animation #reels #explore"
    body = meta["description"].split("\n\n#")[0]
    caption = f"{title}\n\n{body}\n\n{tags}"
    print(f"[{hour:02d}:00] {w.get('story', w['scene'])}: {title}")
    if a.dry_run:
        return
    mid = instagram.publish_reel(instagram.token(), res["mp4"], caption)
    state["posts"].append({"date": day.isoformat(), "hour": hour, "title": title, "media_id": mid})
    state["posts"] = state["posts"][-400:]
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
