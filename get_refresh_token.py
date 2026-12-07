"""BİR KEZ, kendi bilgisayarında çalıştır: YouTube kanalına erişim izni verip refresh token alır.

Kullanım:
    pip install google-auth-oauthlib
    python get_refresh_token.py client_secret.json

Açılan tarayıcıda videoların yükleneceği kanalın Google hesabıyla giriş yap ve izin ver.
Ekrana yazılan 3 değeri GitHub Secrets'a ekle.
"""
import json
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

path = sys.argv[1] if len(sys.argv) > 1 else "client_secret.json"
flow = InstalledAppFlow.from_client_secrets_file(path, SCOPES)
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
info = json.load(open(path))
app = info.get("installed") or info.get("web")
print("\nAşağıdaki 3 değeri GitHub > Settings > Secrets and variables > Actions'a ekle:\n")
print("YT_CLIENT_ID     =", app["client_id"])
print("YT_CLIENT_SECRET =", app["client_secret"])
print("YT_REFRESH_TOKEN =", creds.refresh_token)
