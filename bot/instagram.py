"""Instagram Reels yükleme (Instagram API with Instagram Login).

Video önce Meta sunucusuna doğrudan yüklenir (resumable upload), bu yüzden videonun herkese açık bir
adreste durması gerekmez. Adımlar: konteyner oluştur -> videoyu yükle -> işlenmesini bekle -> yayınla.
"""
from __future__ import annotations

import os
import time

import requests

IG_API = "https://graph.instagram.com/v25.0"
FB_API = "https://graph.facebook.com/v25.0"
API = IG_API
RUPLOAD = "https://rupload.facebook.com/ig-api-upload/v25.0"


class IGError(RuntimeError):
    pass


def _check(r: requests.Response) -> dict:
    try:
        data = r.json()
    except ValueError:
        raise IGError(f"HTTP {r.status_code}: {r.text[:300]}")
    if r.status_code >= 400 or "error" in data:
        err = data.get("error", {})
        raise IGError(f"HTTP {r.status_code}: {err.get('message', data)} (kod {err.get('code')}, {err.get('error_subcode')}) "
                      f"{err.get('error_user_title', '')} {err.get('error_user_msg', '')} | {data}")
    return data


def token() -> str:
    t = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not t:
        raise SystemExit("IG_ACCESS_TOKEN secret'ı eklenmemiş.")
    return t


def me(tok: str) -> dict:
    """Instagram Login token'ı (IG...) graph.instagram.com, Facebook/sistem kullanıcısı token'ı (EAA...)
    graph.facebook.com üzerinden çalışır. İkincisinde hesap numarası IG_USER_ID'den gelir."""
    global API
    if tok.startswith("IG"):
        API = IG_API
        return _check(requests.get(f"{API}/me", params={"fields": "user_id,username", "access_token": tok}, timeout=30))
    API = FB_API
    uid = os.environ.get("IG_USER_ID", "").strip()
    if not uid:
        raise SystemExit("Facebook türü token için IG_USER_ID (Instagram hesap numarası) gerekli.")
    info = _check(requests.get(f"{API}/{uid}", params={"fields": "username", "access_token": tok}, timeout=30))
    try:  # teşhis: hesap türü ve günlük paylaşım kotası
        t = requests.get(f"{API}/{uid}", params={"fields": "username,account_type", "access_token": tok}, timeout=30).json()
        q = requests.get(f"{API}/{uid}/content_publishing_limit", params={"fields": "quota_usage,config", "access_token": tok}, timeout=30).json()
        print(f"   Hesap: {t} | Kota: {q}")
    except Exception as e:
        print(f"   Teşhis alınamadı: {e}")
    return {"user_id": uid, "username": info.get("username")}


def publish_reel(tok: str, path: str, caption: str, log=print) -> str:
    user = me(tok)
    uid = user["user_id"]
    c = _check(requests.post(f"{API}/{uid}/media", data={
        "media_type": "REELS", "upload_type": "resumable", "caption": caption, "share_to_feed": "true",
        "access_token": tok}, timeout=60))
    cid = c["id"]
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        body = f.read()
    r = requests.post(f"{RUPLOAD}/{cid}", data=body, timeout=600, headers={
        "Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size), "Content-Type": "application/octet-stream"})
    if r.status_code == 404:  # sürüm yolu kabul edilmezse sürümsüz dene
        r = requests.post(f"https://rupload.facebook.com/ig-api-upload/{cid}", data=body, timeout=600, headers={
            "Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size), "Content-Type": "application/octet-stream"})
    _check(r)
    status = ""
    for _ in range(60):  # en fazla ~10 dk işlenmesini bekle
        s = _check(requests.get(f"{API}/{cid}", params={"fields": "status_code,status", "access_token": tok}, timeout=30))
        status = s.get("status_code", "")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise IGError(f"Instagram videoyu işleyemedi: {s.get('status')}")
        time.sleep(10)
    else:
        raise IGError(f"Instagram işleme zaman aşımı (durum: {status})")
    p = None
    for attempt in range(4):  # yayınlama bazen geçici hata verir: biraz bekleyip tekrar dene
        try:
            p = _check(requests.post(f"{API}/{uid}/media_publish", data={"creation_id": cid, "access_token": tok}, timeout=60))
            break
        except IGError as e:
            log(f"   Yayınlama denemesi {attempt + 1} başarısız: {e}")
            if attempt == 3:
                raise
            time.sleep(30 * (attempt + 1))
    log(f"   Instagram'da yayınlandı (@{user.get('username')}): {p['id']}")
    return p["id"]


def refresh(tok: str) -> dict:
    """Uzun süreli token'ın süresini uzatır (60 gün). Yeni token değeri dönebilir."""
    return _check(requests.get(f"{API.rsplit('/', 1)[0]}/refresh_access_token",
                               params={"grant_type": "ig_refresh_token", "access_token": tok}, timeout=30))
