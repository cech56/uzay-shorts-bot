"""Lumo uzay Shorts botu: her akşam ertesi günün 24 Short'unu üretir ve saat başlarına zamanlayarak YouTube'a yükler.

    python run_daily.py                       # normal: yarının 24 videosu, 00:00-23:00
    python run_daily.py --dry-run --count 2   # test: 2 video üretir, yüklemez
    python run_daily.py --today-from 15:00    # bugün 15:00'ten itibaren kalan saatler
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import traceback
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import yaml

from bot import adventure, fun_music, music, render, world

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(ROOT, "state", "history.json")


def load_state() -> dict:
    if os.path.exists(STATE):
        return json.load(open(STATE, encoding="utf-8"))
    return {"videos": []}


def save_state(s: dict) -> None:
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


def build_one(args) -> dict:
    w, out_dir = args
    base = os.path.join(out_dir, f"{w['hour']:02d}00")
    gen = fun_music.generate_fun if w["music_style"] in fun_music.STYLES else music.generate_ambient
    wav = gen(base + ".wav", w["duration"] + 1, seed=w["seed"], style=w["music_style"])
    rnd = adventure.render_adventure if w.get("story") else render.render_video
    mp4 = rnd(w, wav, base + ".mp4", base + ".jpg")
    os.remove(wav)
    return {"hour": w["hour"], "mp4": mp4}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--count", type=int, default=None, help="en fazla kaç video (test için)")
    ap.add_argument("--today-from", default=None, help="bugün bu saatten itibaren (ör. 15:00)")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    a = ap.parse_args()

    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    tz = ZoneInfo(cfg["timezone"])
    now = datetime.now(tz)
    if a.today_from:
        day = now.date()
        first_hour = int(a.today_from.split(":")[0])
    else:
        day = now.date() + timedelta(days=1)
        first_hour = 0
    hours = [h for h in cfg["hours"] if h >= first_hour]

    state = load_state()
    done = {(v["date"], v["hour"]) for v in state["videos"] if v.get("video_id")}
    worlds = [w for w in world.plan_day(day, cfg["language"], 24, music=cfg.get("music", "fun"), style=cfg.get("style", "adventure")) if w["hour"] in hours and (day.isoformat(), w["hour"]) not in done]
    if a.count:
        worlds = worlds[: a.count]
    print(f"Gün: {day} | Üretilecek: {len(worlds)} video | Dil: {cfg['language']} | Test: {a.dry_run}")
    if not worlds:
        print("Yapılacak video yok (hepsi zaten yüklenmiş).")
        return

    yt = None
    if not a.dry_run:
        from bot import uploader
        yt = uploader.youtube_client()  # izin geçersizse videoları üretmeden önce durur

    out_dir = os.path.join(ROOT, "out", day.isoformat())
    os.makedirs(out_dir, exist_ok=True)
    by_hour = {w["hour"]: w for w in worlds}
    ok = fail = 0
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futures = [ex.submit(build_one, (w, out_dir)) for w in worlds]
        for fut in futures:
            try:
                res = fut.result()
            except Exception:
                traceback.print_exc()
                fail += 1
                continue
            w = by_hour[res["hour"]]
            meta = world.metadata(w)
            publish = datetime(day.year, day.month, day.day, w["hour"], 0, tzinfo=tz)
            print(f"[{w['hour']:02d}:00] {w['scene']:9s} {meta['title']}")
            if a.dry_run:
                ok += 1
                continue
            review = bool(cfg.get("review_mode"))
            when = None if (review or publish < datetime.now(tz) + timedelta(minutes=20)) else publish
            try:
                vid = uploader.upload(yt, res["mp4"], meta["title"], meta["description"], meta["tags"],
                                      str(cfg["category_id"]), cfg["language"], when,
                                      review=review, made_for_kids=bool(cfg.get("made_for_kids", False)))
            except Exception as e:
                traceback.print_exc()
                fail += 1
                if "quota" in str(e).lower() or "uploadLimitExceeded" in str(e):
                    print("YouTube günlük yükleme sınırına ulaşıldı, kalanlar sonraki çalışmada denenecek.")
                    ex.shutdown(cancel_futures=True)
                    break
                continue
            print(f"   yüklendi: https://youtu.be/{vid}  ({'şimdi' if when is None else when.strftime('%d.%m %H:%M')})")
            state["videos"].append({"date": day.isoformat(), "hour": w["hour"], "scene": w["scene"], "place": w["place"],
                                    "title": meta["title"], "video_id": vid, "publish_at": publish.isoformat()})
            save_state(state)
            os.remove(res["mp4"])
            ok += 1
    print(f"\nBitti: {ok} başarılı, {fail} hatalı.")
    if not a.dry_run:
        shutil.rmtree(out_dir, ignore_errors=True)
    if fail and not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
