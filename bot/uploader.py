"""YouTube Data API v3 ile yükleme (OAuth refresh token ile, tarayıcısız)."""
from __future__ import annotations

import os
import time
from datetime import datetime

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def youtube_client():
    creds = Credentials(
        None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        # scopes verilmez: yenilemede sadece token oluşturulurken verilen izin (youtube.upload) kullanılır
    )
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    try:
        creds.refresh(Request())  # izni videoları üretmeden ÖNCE kontrol et
    except RefreshError as e:
        raise SystemExit(
            f"YouTube izni geçersiz: {e}\n"
            "- 'unauthorized_client': refresh token, YT_CLIENT_ID/YT_CLIENT_SECRET'ten farklı bir client ile alınmış.\n"
            "  (OAuth Playground'da ayarlardan 'Use your own OAuth credentials' işaretlenmeli.)\n"
            "- 'invalid_grant': token süresi dolmuş ya da iptal edilmiş (Testing modunda 7 gün)."
        )
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(yt, path: str, title: str, description: str, tags: list[str], category_id: str,
           language: str, publish_at: datetime | None, synthetic: bool = False,
           review: bool = False, made_for_kids: bool = False) -> str:
    status = {
        # publishAt sadece private videoda çalışır; o saatte otomatik herkese açık olur.
        # Zamanı yoksa ve inceleme modu kapalıysa hemen yayınlanır.
        "privacyStatus": "private" if (publish_at is not None or review) else "public",
        "selfDeclaredMadeForKids": made_for_kids,
        "containsSyntheticMedia": synthetic,  # çizgi animasyon, gerçekçi görüntü değil
    }
    if publish_at is not None:
        status["publishAt"] = publish_at.isoformat()
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": category_id,
            "defaultLanguage": language,
            "defaultAudioLanguage": language,
        },
        "status": status,
    }
    media = MediaFileUpload(path, mimetype="video/mp4", chunksize=16 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    import socket
    import ssl
    import httplib2
    resp, retries = None, 0
    while resp is None:
        try:
            _, resp = req.next_chunk()
            retries = 0
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and retries < 8:
                retries += 1
                time.sleep(min(2 ** retries, 60))
                continue
            raise
        except (BrokenPipeError, ConnectionError, socket.timeout, ssl.SSLError, httplib2.HttpLib2Error, OSError) as e:
            # Büyük dosyalarda bağlantı kopabiliyor: yükleme kaldığı yerden devam eder
            if retries < 8:
                retries += 1
                print(f"  Bağlantı koptu ({e.__class__.__name__}), {retries}. kez yeniden deneniyor...")
                time.sleep(min(2 ** retries, 60))
                continue
            raise
    return resp["id"]


def set_thumbnail(yt, video_id: str, jpg: str) -> None:
    """Özel küçük resim (kanalın telefonla doğrulanmış olması gerekir; değilse sessizce atlanır)."""
    try:
        yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(jpg, mimetype="image/jpeg")).execute()
    except HttpError as e:
        print(f"  Küçük resim ayarlanamadı (kanal doğrulanmamış olabilir): {e.resp.status}")
