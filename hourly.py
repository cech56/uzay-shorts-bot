"""Lumo ve Nova saatlik yayın döngüsü.

GitHub'ın zamanlayıcısı saatlerce gecikebildiği için bot ona güvenmez: bir kez başlayınca ~5,5 saat açık
kalır, her saat başından birkaç dakika önce o saatin videosunu üretir ve YouTube'a (hemen herkese açık)
ve Instagram'a (Reels) yükler. Süresi dolunca kendini yeniden başlatır (iş akışı dosyası bunu yapar).

    python hourly.py                     # döngü
    python hourly.py --once --hour 14    # tek saat (test)
    python hourly.py --dry-run --once    # üret, yükleme
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
import traceback
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import yaml

from bot import instagram, world
from run_daily import build_one

ROOT = os.path.dirname(os.path.abspath(__file__))
YT_STATE = os.path.join(ROOT, "state", "history.json")
IG_STATE = os.path.join(ROOT, "state", "instagram.json")
LEAD_MIN = 4          # saat başından kaç dakika önce üretime başlansın
BUDGET_H = 5.5        # tek çalışmanın süresi (GitHub iş sınırı 6 saat)


def load(path, key):
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {key: []}


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def git_sync(msg):
    """Kayıtları depoya yaz, böylece sonraki çalışma aynı saati tekrar yüklemez."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    subprocess.run(["git", "add", "state"], cwd=ROOT)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
        return
    subprocess.run(["git", "commit", "-qm", msg], cwd=ROOT)
    for _ in range(4):
        subprocess.run(["git", "pull", "-q", "--rebase", "-X", "theirs", "origin", "main"], cwd=ROOT)
        if subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ROOT).returncode == 0:
            return
        time.sleep(5)


class Bot:
    def __init__(self, dry: bool):
        self.dry = dry
        self.cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
        self.tz = ZoneInfo(self.cfg["timezone"])
        self.yt = None
        self.yt_blocked_until = None
        if not dry and os.environ.get("YT_REFRESH_TOKEN"):
            from bot import uploader
            self.uploader = uploader
            self.yt = uploader.youtube_client()
        self.ig = None if dry else (os.environ.get("IG_ACCESS_TOKEN") or None)

    def needs(self, slot: datetime):
        d, h = slot.date().isoformat(), slot.hour
        yt_s, ig_s = load(YT_STATE, "videos"), load(IG_STATE, "posts")
        need_yt = (self.yt is not None or self.dry) and not any(v["date"] == d and v["hour"] == h and v.get("video_id") for v in yt_s["videos"])
        need_ig = (self.ig is not None or self.dry) and not any(p["date"] == d and p["hour"] == h and p.get("platform", "instagram") == "instagram" for p in ig_s["posts"])
        if self.yt_blocked_until and datetime.now(self.tz) < self.yt_blocked_until:
            need_yt = False
        return need_yt, need_ig

    def process(self, slot: datetime):
        if slot.hour not in self.cfg["hours"]:
            return
        need_yt, need_ig = self.needs(slot)
        if not (need_yt or need_ig):
            print(f"[{slot:%d.%m %H:00}] zaten yayınlanmış.")
            return
        cfg = self.cfg
        w = next(x for x in world.plan_day(slot.date(), cfg["language"], 24, music=cfg.get("music", "fun"),
                                           style=cfg.get("style", "adventure")) if x["hour"] == slot.hour)
        meta = world.metadata(w)
        out = os.path.join(ROOT, "out", "hourly")
        os.makedirs(out, exist_ok=True)
        t0 = time.time()
        res = build_one((w, out))
        print(f"[{slot:%d.%m %H:00}] {w.get('story', w['scene'])}: {meta['title']}  (üretim {time.time() - t0:.0f} sn)")
        if self.dry:
            return
        # saat başına kadar bekle, sonra yayınla
        wait = (slot - datetime.now(self.tz)).total_seconds()
        if 0 < wait < 600:
            time.sleep(wait)
        if need_yt:
            try:
                vid = self.uploader.upload(self.yt, res["mp4"], meta["title"], meta["description"], meta["tags"],
                                           str(cfg["category_id"]), cfg["language"], None,
                                           review=bool(cfg.get("review_mode")), made_for_kids=bool(cfg.get("made_for_kids", False)))
                s = load(YT_STATE, "videos")
                s["videos"].append({"date": slot.date().isoformat(), "hour": slot.hour, "scene": w.get("story", w["scene"]),
                                    "place": w["place"], "title": meta["title"], "video_id": vid, "publish_at": slot.isoformat()})
                save(YT_STATE, s)
                print(f"   YouTube: https://youtu.be/{vid}")
            except Exception as e:
                print(f"   YouTube HATA: {e}")
                if "uploadLimitExceeded" in str(e) or "exceeded the number of videos" in str(e):
                    self.yt_blocked_until = datetime.now(self.tz) + timedelta(hours=3)
                    print("   YouTube yükleme sınırı: 3 saat YouTube'a yükleme denenmeyecek.")
        if need_ig:
            title = meta["title"].replace(" #shorts", "")
            tags = ("#uzay #galaksi #evren #lumo #nova #animasyon #reels #keşfet" if cfg["language"] == "tr"
                    else "#space #galaxy #universe #lumo #nova #animation #reels #explore")
            caption = f"{title}\n\n{meta['description'].split(chr(10) * 2 + '#')[0]}\n\n{tags}"
            for attempt in range(3):  # Instagram yüklemesi bazen geçici hata verir: baştan tekrar dene
                try:
                    mid = instagram.publish_reel(self.ig, res["mp4"], caption)
                    s = load(IG_STATE, "posts")
                    s["posts"].append({"date": slot.date().isoformat(), "hour": slot.hour, "platform": "instagram",
                                       "title": title, "media_id": mid})
                    s["posts"] = s["posts"][-800:]
                    save(IG_STATE, s)
                    break
                except Exception as e:
                    print(f"   Instagram HATA (deneme {attempt + 1}): {str(e)[:300]}")
                    time.sleep(40)
        try:
            os.remove(res["mp4"])
        except OSError:
            pass
        git_sync(f"yayın: {slot:%Y-%m-%d %H}:00")

    def loop(self):
        end = time.time() + BUDGET_H * 3600
        while True:
            now = datetime.now(self.tz)
            cur = now.replace(minute=0, second=0, microsecond=0)
            if now.minute < 30:  # geç kalınmış bu saati hemen yakala
                try:
                    self.process(cur)
                except Exception:
                    traceback.print_exc()
            nxt = cur + timedelta(hours=1)
            wake = nxt - timedelta(minutes=LEAD_MIN)
            wait = (wake - datetime.now(self.tz)).total_seconds()
            if time.time() + max(wait, 0) + 600 > end:
                print("Bu çalışmanın süresi doldu, yenisi başlatılacak.")
                return
            if wait > 0:
                print(f"Sonraki: {nxt:%H:00} (uyanma {wake:%H:%M})")
                time.sleep(wait)
            try:
                self.process(nxt)
            except Exception:
                traceback.print_exc()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--hour", type=int, default=None)
    a = ap.parse_args()
    bot = Bot(a.dry_run)
    if a.once:
        now = datetime.now(bot.tz)
        slot = now.replace(hour=a.hour if a.hour is not None else now.hour, minute=0, second=0, microsecond=0)
        bot.process(slot)
    else:
        bot.loop()


if __name__ == "__main__":
    main()
