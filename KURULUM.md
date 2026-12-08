# Lumo Uzay Shorts Botu

GitHub'da sürekli açık duran bir döngü olarak çalışır (`hourly.yml`): her saat başından birkaç dakika önce o saatin videosunu üretir, saat başında **YouTube'a (Shorts) ve Instagram'a (Reels)** yayınlar. Döngü ~5,5 saatte bir kendini yeniden başlatır; GitHub'ın gecikebilen zamanlayıcısına bağımlı değildir.

- **Karakter:** Lumo. Sıcak renkte parlayan, kocaman gözlü, kuyruğu kuyruklu yıldız gibi süzülen küçük bir gezgin.
- **Her video farklı bir dünya:** 8 sahne türü var (nebula, sarmal galaksi, uçan adalar, halkalı gezegen, kristal vadi, kutup ışıkları, kara delik, ışık denizi). Bunlar 7 renk paleti, rastgele dünya adları, kayan yıldızlar, uzay balinası, gezegenler ve şaşırma anlarıyla karışır. Bir gün içinde aynı sahne arka arkaya gelmez.
- **Ekrandaki yazılar:** İlk 3 saniyede merak uyandıran bir cümle, ardından "DÜNYA #4821 – Velora Nebulası", sonda "1 saat sonra yeni dünya".
- **Müzik:** Her video için sıfırdan üretilen sözsüz uzay müziği. Telif riski yok.
- **Stok görüntü kullanılmıyor:** Her şey kodla sıfırdan çiziliyor.
- **Tamamen ücretsiz.**

## Kurulum (bir kerelik)

### 1) Repoyu herkese açık yap (önerilir)
Repo > **Settings** > en altta **Change visibility** > **Public**.
Özel repolarda ayda 2000 dakikalık bedava süre var ve bu süre manzara botuyla ortak kullanılıyor. Public repoda süre sınırsız. Şifreler (secrets) public repoda da gizli kalır.

### 2) Yeni kanal için YouTube izni (refresh token)
Manzara botuyla **aynı Google projesini** kullanıyoruz, sadece izni yeni kanal veriyor.

1. https://developers.google.com/oauthplayground adresini aç.
2. Sağ üstteki ⚙️ simgesine bas, **Use your own OAuth credentials** kutusunu işaretle, manzara botunda kullandığın Client ID ve Client Secret'ı yaz.
3. Soldaki kutuya `https://www.googleapis.com/auth/youtube.upload` yaz ve **Authorize APIs**'e bas.
4. Giriş ekranında **uzay kanalının hesabını** seç. Kanal bir marka hesabıysa listeden uzay kanalını seç. Manzara kanalını seçme!
5. **Exchange authorization code for tokens**'a bas. Çıkan **Refresh token**'ı kopyala.

### 3) Şifreleri bu repoya ekle
Repo > **Settings > Secrets and variables > Actions > New repository secret**:
- `YT_CLIENT_ID`: manzara botundaki Client ID ile aynı
- `YT_CLIENT_SECRET`: manzara botundaki Client Secret ile aynı
- `YT_REFRESH_TOKEN`: 2. adımda aldığın **yeni** token

Client Secret elinde yoksa: Google Cloud Console > **APIs & Services > Credentials** > OAuth client'ına gir > **Add secret**. Yeni bir secret oluşturulur, eskisi de çalışmaya devam eder, manzara botu bozulmaz.

### 4) Test
Repo > **Actions > Lumo Uzay Shorts > Run workflow**: `dry_run` işaretli, `count` = 2. Yaklaşık 3 dakika sürer. Bitince sayfanın altındaki **Artifacts** bölümünden videoları indirip izle. YouTube'a hiçbir şey yüklenmez.

### 5) Başlat
- Bugünden başlamak için: **Run workflow** > `dry_run` işaretini kaldır > `today_from` = bir sonraki saat (ör. `23:00`).
- Sonrasında her gece 23:45'te kendiliğinden çalışır.

## Ayarlar (`config.yaml`)
- `language: en` yaparsan yazılar ve başlıklar İngilizce olur (yabancı kitle).
- `hours`: yayın saatleri. Gece saatlerini çıkarabilirsin.
- `review_mode: true` yaparsan videolar "Özel" yüklenir, sen bakıp yayınlarsın.

## Kota
Manzara botuyla aynı Google projesi kullanılıyor. Günlük yükleme sınırı ikisi için ortak. Bugünkü durumda manzara ~11 + uzay 24 = 35 video, sınırın altında.

## Dürüst notlar
- YouTube, birbirine çok benzeyen seri üretim videoların **para kazanmasını** kısıtlayabiliyor. Bu yüzden her videoda sahne, renk, olay ve müzik değişiyor. Ama garanti yok. İlk haftalarda izlenme ve yorumlara bakıp ayarlamak lazım.
- `made_for_kids: false` ayarlı (genel izleyici). Kanalı özellikle çocuklara yönelik yaparsan bunu `true` yapman yasal olarak gerekir.

## Instagram Reels (isteğe bağlı)
Bot her saat başı, YouTube'daki videonun aynısını Instagram'a Reels olarak da paylaşır. `IG_ACCESS_TOKEN` secret'ı eklenmezse bu kısım sessizce atlanır.

1. Instagram hesabını **profesyonel** yap: Ayarlar > Hesap türü ve araçlar > Profesyonel hesaba geç > İçerik üreticisi.
2. https://developers.facebook.com/apps > **Uygulama oluştur** > kullanım alanı olarak **Instagram API** (Instagram'da mesaj ve içerik yönetimi).
3. Uygulama panelinde **Uygulama rolleri > Roller > Instagram Test Kullanıcıları** bölümüne Instagram kullanıcı adını ekle. Instagram'da Ayarlar > Uygulamalar ve web siteleri > **Test kullanıcısı davetleri** bölümünden daveti kabul et.
4. Panelde **Instagram > API setup with Instagram login > Generate access tokens > Add account** > Instagram'la giriş yap > çıkan token'ı kopyala.
5. GitHub'da `IG_ACCESS_TOKEN` adıyla secret olarak ekle.

Not: Instagram hesabı bir Facebook Sayfasına bağlı olmalı (lumo.nova → "lumo ve nova" sayfası). Bağlı değilken Meta yayınlamada 2207085 hatası veriyor. Token, süresi dolmayan sistem kullanıcısı token'ıdır. Instagram API ile 24 saatte en fazla 50 paylaşım yapılabilir.
