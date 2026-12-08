"""Macera Short'ları: Dünya'ya benzeyen ama gökyüzünde gezegenler ve galaksi olan dünyalarda Lumo'nun yolculuğu.

Hikâyeler:
  mountains: katman katman dağların arasından geçer (bazı zirveler önünden akar)
  ocean:     uzay okyanusunun üstünde uçar, sıçratarak dalar, su altında yüzer, fırlayıp çıkar
  forest:    ışıklı ağaçların arasında süzülüp yıldız meyvelerini toplar
  escape:    kızıl kanyonda düşen meteorlardan kaçar

Kamera yana kayar. Uzak katmanlar yavaş, yakın katmanlar hızlı akar (derinlik hissi). Uzaktaki katmanlara
atmosfer sisi, kar, ağaçlar ve kenar ışığı eklenir. Her şey kodla sıfırdan çizilir.
"""
from __future__ import annotations

import math
import random
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from bot.render import (FPS, GOLD, Lumo, Sprite, blur_add, from_pil, from_pil_add, glow, lowres_noise, paste, rgb,
                        sphere, text_layer, vignette, window)
from bot.world import TEXT

W, H = 720, 1280

SKIES = {
    "day":    {"stops": ["#16337e", "#4f9bd6", "#f4c9ad", "#f4c9ad"], "stars": 0.25, "gal": 0.15, "sun": "#fff1d6"},
    "sunset": {"stops": ["#17123f", "#743a78", "#ff9a5a", "#ff9a5a"], "stars": 0.55, "gal": 0.35, "sun": "#ffd29a"},
    "dusk":   {"stops": ["#061a2d", "#1e5a6c", "#93e2c6", "#93e2c6"], "stars": 0.65, "gal": 0.45, "sun": "#e8fff4"},
    "night":  {"stops": ["#040716", "#0f1a42", "#3c4382", "#3c4382"], "stars": 1.0, "gal": 0.9, "sun": "#c9d6ff"},
    "rose":   {"stops": ["#280e3b", "#9c4b8a", "#ffd0b0", "#ffd0b0"], "stars": 0.45, "gal": 0.3, "sun": "#fff0e0"},
}


# ------------------------------------------------------------------ temel parçalar
def noise2d(nrng, rows: int, width: int, cells=(180, 70, 24, 8)) -> np.ndarray:
    """Her iki eksende aynı ölçekte doku (dikey çizgi olmaz)."""
    out = np.zeros((rows, width), np.float32)
    amp, tot = 1.0, 0.0
    for c in cells:
        small = nrng.random((rows // c + 3, width // c + 3)).astype(np.float32)
        img = Image.fromarray((small * 255).astype(np.uint8)).resize(((width // c + 3) * c, (rows // c + 3) * c), Image.BICUBIC)
        out += np.asarray(img, np.float32)[:rows, :width] / 255 * amp
        tot += amp
        amp *= 0.6
    return out / tot


def noise1d(n: int, scale: float, rng: random.Random) -> np.ndarray:
    pts = np.array([rng.random() for _ in range(int(n / scale) + 3)], np.float32)
    x = np.arange(n, dtype=np.float32) / scale
    i = x.astype(int)
    f = x - i
    f = f * f * (3 - 2 * f)
    return pts[i] * (1 - f) + pts[i + 1] * f


def heights(n: int, rng: random.Random, base: float, parts) -> np.ndarray:
    """parts: (genlik [H oranı], dalga boyu [px], tür) -> sırt çizgisinin y değeri (px)."""
    h = np.full(n, base * H, np.float32)
    for amp, scale, kind in parts:
        v = noise1d(n, scale, rng)
        if kind == "ridge":
            v = 1 - np.abs(2 * v - 1)
            v = v ** 1.6
        elif kind == "mesa":
            v = np.clip((v - 0.45) * 7, 0, 1)
        h -= v * amp * H
    return h


def render_layer(h: np.ndarray, rng: random.Random, nrng, dark, lit, fog_col, fog: float, sun_left: bool,
                 snow: float = 0.0, mist: float = 0.4, tex_amt: float = 0.25, rim=None):
    """Sırt çizgisinin altını gölgeli, dokulu, sisli doldurur. Dönüş: (RGBA uint8 şerit, üst y)."""
    width = len(h)
    y0 = int(max(0, h.min() - 6))
    rows = H - y0
    Y = np.arange(y0, H, dtype=np.float32)[:, None]
    depth = Y - h[None, :]
    alpha = np.clip(depth + 0.7, 0, 1)
    slope = np.convolve(np.gradient(h), np.ones(31) / 31, mode='same')
    lit_amt = np.clip(0.5 + (slope if sun_left else -slope) * 1.6, 0.05, 1)[None, :]
    tex = noise2d(nrng, rows, width)
    shade = np.exp(-np.clip(depth, 0, None) / (rows * 0.45 + 1))
    dark, lit, fog_col = (np.asarray(c, np.float32) for c in (dark, lit, fog_col))
    k = (lit_amt * 0.65 + 0.35) * shade
    col = dark + (lit - dark) * k[..., None]
    col *= (1 - tex_amt / 2 + tex_amt * tex)[..., None]
    if snow > 0:
        peak = np.clip((np.percentile(h, 35) - h) / (H * 0.08), 0, 1)[None, :]
        sdepth = snow * H * 0.06 * peak * (0.6 + 0.8 * tex)
        smask = (depth < sdepth) & (peak > 0.05)
        scol = np.array([0.93, 0.95, 1.0], np.float32) * (0.55 + 0.45 * lit_amt)[..., None]
        col = np.where(smask[..., None], scol, col)
    if rim is not None:
        col += np.asarray(rim, np.float32) * (np.exp(-np.clip(depth, 0, None) / 2.5) * lit_amt)[..., None] * 0.8
    vfog = fog + (1 - fog) * mist * np.clip(depth / (rows + 1), 0, 1) ** 1.5
    col = col * (1 - vfog[..., None]) + fog_col * vfog[..., None]
    arr = np.concatenate([np.clip(col, 0, 1), alpha[..., None]], -1)
    return (arr * 255).astype(np.uint8), y0


def add_trees(strip: np.ndarray, y0: int, h: np.ndarray, rng: random.Random, color, density: float, size: float, kind="pine"):
    img = Image.fromarray(strip, "RGBA")
    d = ImageDraw.Draw(img)
    c = tuple(int(v * 255) for v in color) + (255,)
    x = rng.uniform(0, 20)
    slope = np.gradient(h)
    while x < len(h) - 2:
        xi = int(x)
        if abs(slope[xi]) < 1.2:
            th = rng.uniform(0.6, 1.3) * size
            by = h[xi] - y0 + th * 0.12
            if kind == "pine":
                for k in range(3):
                    w_ = th * (0.42 - k * 0.1)
                    ty = by - th * (0.3 + k * 0.28)
                    d.polygon([(xi - w_, ty + th * 0.35), (xi + w_, ty + th * 0.35), (xi, ty - th * 0.08)], fill=c)
                d.line([(xi, by), (xi, by - th * 0.3)], fill=c, width=max(1, int(th * 0.06)))
            else:
                d.ellipse([xi - th * 0.35, by - th, xi + th * 0.35, by - th * 0.35], fill=c)
                d.line([(xi, by), (xi, by - th * 0.4)], fill=c, width=max(1, int(th * 0.08)))
        x += rng.uniform(0.5, 1.6) / density * size
    return np.asarray(img)


def paste_strip(frame: np.ndarray, strip: np.ndarray, y0: int, xoff: float, k: float = 1.0) -> None:
    xo = int(xoff)
    crop = strip[:, xo:xo + W]
    if crop.shape[1] < W:
        return
    c = crop.astype(np.float32) / 255
    a = c[..., 3:4] * k
    reg = frame[y0:y0 + c.shape[0]]
    reg *= 1 - a
    reg += c[..., :3] * a


def smooth(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


# ------------------------------------------------------------------ gökyüzü
def build_sky(sk: dict, rng: random.Random, nrng, sun_left: bool):
    g = np.linspace(0, 1, H, dtype=np.float32)
    stops = [rgb(c) for c in sk["stops"]]
    xp = [0, 0.33, 0.6, 1.0]
    col = np.stack([np.interp(g, xp, [s[i] for s in stops]) for i in range(3)], -1)
    sky = np.repeat(col[:, None, :], W, axis=1).astype(np.float32)
    # galaksi şeridi
    y, x = np.mgrid[:H, :W].astype(np.float32)
    a, b = rng.uniform(-0.9, 0.9), rng.uniform(0.05, 0.3) * H
    dist = np.abs(y - (a * (x - W / 2) + b)) / math.sqrt(1 + a * a)
    band = np.exp(-(dist / (H * 0.09)) ** 2) * (0.25 + lowres_noise(nrng, H, W) ** 2 * 1.6)
    fade = np.clip(1 - y / (H * 0.6), 0, 1)
    sky += (band * fade * sk["gal"] * 0.35)[..., None] * np.array([0.85, 0.8, 1.0], np.float32)
    # yıldızlar
    n = 900
    xs, ys = nrng.integers(0, W, n), (nrng.random(n) ** 1.4 * H * 0.6).astype(int)
    br = (nrng.random(n) ** 2.5 * 0.9 + 0.1) * sk["stars"] * (1 - ys / (H * 0.62))
    np.add.at(sky, (ys, xs), br[:, None])
    # gezegenler
    for i in range(rng.choice([1, 2, 2])):
        pr = int(W * (rng.uniform(0.12, 0.22) if i == 0 else rng.uniform(0.04, 0.07)))
        pc = rgb(rng.choice(["#c78bff", "#7fc8ff", "#ffb38a", "#9effd0", "#ff8fb6"])) * 0.85 + 0.15
        im = sphere(pr, pc, rng)
        if i == 0 and rng.random() < 0.6:
            big = Image.new("RGBA", (pr * 5, pr * 5), (0, 0, 0, 0))
            dd = ImageDraw.Draw(big)
            cx = cy = pr * 2.5
            tilt = rng.uniform(0.18, 0.3)
            for k in range(8):
                rr = pr * (1.45 + k * 0.08)
                dd.ellipse([cx - rr, cy - rr * tilt, cx + rr, cy + rr * tilt], outline=tuple(int(v * 255) for v in pc) + (110 - k * 8,), width=max(2, pr // 30))
            front = big.copy()
            fm = Image.new("L", big.size, 0)
            ImageDraw.Draw(fm).rectangle([0, cy, big.width, big.height], fill=255)
            back = big.copy()
            back.putalpha(Image.fromarray((np.asarray(big.getchannel("A")) * (1 - np.asarray(fm) / 255)).astype(np.uint8)))
            canvas = back
            canvas.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))
            front.putalpha(Image.fromarray((np.asarray(front.getchannel("A")) * (np.asarray(fm) / 255)).astype(np.uint8)))
            canvas.alpha_composite(front)
            im = canvas
        sp = from_pil(im)
        px = rng.uniform(0.15, 0.85) * W
        py = rng.uniform(0.1, 0.32) * H
        haze = 0.55 if sk is SKIES["day"] else 0.85
        paste(sky, sp, px, py, haze)
    # güneş / yıldız
    sx = W * (0.2 if sun_left else 0.8) + rng.uniform(-60, 60)
    sy = H * rng.uniform(0.42, 0.52)
    sc = rgb(sk["sun"])
    paste(sky, glow(W * 0.75, sc, 2.2, 0.55), sx, sy, 1, add=True)
    paste(sky, glow(46, [1, 1, 1], 1.2, 1.2), sx, sy, 1, add=True)
    # bulutlar
    cl = noise2d(nrng, H // 3, W, (200, 80, 30))
    cl = np.clip((cl - 0.55) * 3, 0, 1) ** 1.5
    cloud = np.zeros((H, W), np.float32)
    cloud[int(H * 0.25):int(H * 0.25) + H // 3] = cl
    cloud = np.asarray(Image.fromarray((cloud * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(6)), np.float32) / 255
    ccol = stops[2] * 0.7 + 0.3
    sky = sky * (1 - cloud[..., None] * 0.5) + ccol * cloud[..., None] * 0.5
    return np.clip(sky, 0, 1.3), (sx, sy)


def god_rays(sun, color, rng) -> Sprite:
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    sx, sy = sun
    for _ in range(9):
        ang = rng.uniform(math.pi * 0.15, math.pi * 0.85) + (0 if sx < W / 2 else 0)
        spread = rng.uniform(0.02, 0.05)
        far = H * 1.6
        p1 = (sx + math.cos(ang - spread) * far * (1 if sx < W / 2 else -1), sy + math.sin(ang - spread) * far)
        p2 = (sx + math.cos(ang + spread) * far * (1 if sx < W / 2 else -1), sy + math.sin(ang + spread) * far)
        v = rng.randint(14, 30)
        d.polygon([(sx, sy), p1, p2], fill=tuple(int(v * c) for c in color))
    return from_pil_add(img.filter(ImageFilter.GaussianBlur(18)))


# ------------------------------------------------------------------ Lumo çizimi (aksiyonlu)
class Actor:
    def __init__(self, rim, kind="lumo", R=60):
        self.l = Lumo(R, rim, kind)
        R = self.l.R
        self.tails = []
        for sp in self.l.tails:
            arr = np.clip(sp.rgb, 0, 1)
            h_, w_ = arr.shape[:2]
            S = int(max(h_, w_) * 2.1)
            canvas = np.zeros((S, S, 3), np.float32)
            ox, oy = S // 2 - w_ // 2, S // 2 - int(R * 0.15)
            canvas[oy:oy + h_, ox:ox + w_] = arr
            self.tails.append(Image.fromarray((canvas * 255).astype(np.uint8)))
        self.trail = self.l.trail
        self.drop = glow(5, [0.8, 0.95, 1.0], 1.4, 1.0)

    def draw(self, frame, t, x, y, vx, vy, state, hist, tint=None, spin=0.0, scale=1.0):
        """vx, vy: dünyaya göre hız (px/s). hist: geçmiş ekran konumları (iz için)."""
        l, R = self.l, self.l.R
        for k, (px, py) in enumerate(hist):
            f = 1 - (k + 1) / (len(hist) + 1)
            paste(frame, self.trail, px, py, f * 0.55, add=True)
        paste(frame, l.glow, x, y, (0.85 + 0.15 * math.sin(t * 2.2)) * scale, add=True)
        sp_ = math.hypot(vx, vy) + 1e-6
        dx, dy = -vx / 380, -vy / 380 + 0.55
        n = math.hypot(dx, dy) + 1e-6
        theta = math.degrees(math.atan2(dy / n, dx / n))
        tail = self.tails[int(t * 7.5) % len(self.tails)].rotate(90 - theta, resample=Image.BILINEAR)
        if abs(scale - 1) > 0.02:
            tail = tail.resize((int(tail.width * scale), int(tail.height * scale)), Image.BILINEAR)
        paste(frame, from_pil_add(tail), x, y + R * 0.15 * scale, 1.0, add=True)
        tilt = max(-24.0, min(24.0, -vx * 0.045 + vy * 0.02 * (1 if vx > 0 else -1)))
        img = l.states[state]
        breathe = (1 + 0.03 * math.sin(t * 2.1)) * scale
        img = img.resize((int(img.width * breathe), int(img.height * breathe)), Image.BILINEAR)
        ax, ay = l.anchor[0] * breathe, l.anchor[1] * breathe
        img = img.rotate(tilt + spin, resample=Image.BICUBIC, center=(ax, ay))
        body = from_pil(img)
        if tint is not None:
            body.rgb *= np.asarray(tint, np.float32)
        paste(frame, body, x + (img.width / 2 - ax), y + (img.height / 2 - ay))
        rad = math.radians(tilt + spin)
        txp, typ = l.tip
        c, s_ = math.cos(-rad), math.sin(-rad)
        paste(frame, l.star_glow, x + (txp * c - typ * s_) * R * breathe, y + (txp * s_ + typ * c) * R * breathe,
              0.6 + 0.4 * math.sin(t * 3.3), add=True)
        return tilt


def blink_state(t, base="open"):
    b = t % 3.4
    if 0.05 < b < 0.12:
        return "closed"
    if b < 0.17:
        return "half"
    return base


# ------------------------------------------------------------------ hikâyeler
def story_mountains(w, rng, nrng, sky, sun, sun_left, dur, warp):
    sk = SKIES[w["sky"]]
    fog_col = rgb(sk["stops"][2])
    speed = rng.uniform(230, 290)
    total = speed * dur
    rock = [rgb(c) for c in rng.choice([("#2a2638", "#9d8fb8"), ("#1f2a33", "#8fb0b8"), ("#2c2230", "#c99aa8")])]
    veg = rgb(rng.choice(["#1e4a40", "#2b3f66", "#4a2a52", "#22503a"]))
    rim = rgb(sk["sun"]) * 0.7
    cfg = [  # parallaks, taban, parçalar, sis, kar, ağaç
        (0.10, 0.60, [(0.22, 300, "ridge"), (0.04, 60, "n")], 0.72, 1.0, None),
        (0.25, 0.66, [(0.19, 230, "ridge"), (0.05, 50, "n")], 0.5, 0.8, None),
        (0.55, 0.76, [(0.2, 210, "ridge"), (0.04, 40, "n")], 0.25, 0.3, 26),
        (0.95, 0.88, [(0.14, 190, "ridge"), (0.03, 30, "n")], 0.06, 0.0, 40),
    ]
    layers = []
    for par, base, parts, fog, snow, tree in cfg:
        width = int(total * par) + W + 4
        h = heights(width, rng, base, parts)
        dark = rock[0] * (1 - fog * 0.3)
        lit = rock[1] if tree is None else rock[1] * 0.5 + veg * 0.5
        strip, y0 = render_layer(h, rng, nrng, dark, lit, fog_col, fog, sun_left, snow=snow, rim=rim)
        if tree:
            tc = veg * 0.45 * (1 - fog) + fog_col * fog
            strip = add_trees(strip, y0, h, rng, tc, 0.12, tree)
        layers.append((par, strip, y0, h))
    fg_h = heights(int(total * 1.35) + W + 4, rng, 1.02, [(0.1, 120, "ridge")])
    fg, fgy = render_layer(fg_h, rng, nrng, veg * 0.12, veg * 0.3, fog_col, 0.0, sun_left, mist=0.0)
    fg = add_trees(fg, fgy, fg_h, rng, veg * 0.1, 0.1, 70)
    fg = np.asarray(Image.fromarray(fg, "RGBA").filter(ImageFilter.GaussianBlur(3)))
    rays = god_rays(sun, rgb(sk["sun"]), rng)
    near_par, near_h = layers[2][0], layers[2][3]
    ph = rng.uniform(0, 6)

    def lumo_path(t):
        cam = speed * warp(t)
        sx = W * 0.45 + math.sin(t * 0.7 + ph) * W * 0.17
        wx = int(cam * near_par + sx)
        win = near_h[max(0, wx - 60): wx + 160]
        top = float(win.min()) if len(win) else H * 0.6
        weave = math.sin(t * 1.1 + ph) * 0.5 + 0.5
        y = (top - 40) * (1 - weave) + (top + 50) * weave   # bazen zirvelerin arkasına girer
        y = min(max(y, H * 0.3), H * 0.6)
        intro = 1 - smooth(t / 1.6)
        return sx - intro * W * 0.6, y, speed * near_par

    def draw(frame, t, actor, state_fn, hist):
        cam = speed * warp(t)
        paste(frame, rays, W / 2, H / 2, 0.8 + 0.2 * math.sin(t * 0.6), add=True)
        for i, (par, strip, y0, _) in enumerate(layers):
            if i == 2:
                lumo_draw()
            paste_strip(frame, strip, y0, cam * par)
        paste_strip(frame, fg, fgy, cam * 1.35)

    state = {}

    def lumo_draw():
        state["fn"]()

    return draw, lumo_path, state, {}


def story_ocean(w, rng, nrng, sky, sun, sun_left, dur, warp):
    sk = SKIES[w["sky"]]
    fog_col = rgb(sk["stops"][2])
    speed = rng.uniform(200, 250)
    total = speed * dur
    yh, yw = int(H * 0.5), int(H * 0.6)
    isl_h = heights(int(total * 0.1) + W + 4, rng, 0.505, [(0.06, 160, "ridge"), (0.02, 40, "n")])
    isl, isly = render_layer(isl_h, rng, nrng, rgb("#2a2a44"), rgb("#7a7aa8"), fog_col, 0.6, sun_left, snow=0.0, mist=0.0)
    isl[(np.arange(isl.shape[0]) + isly) >= yh] = 0
    # yüzey: gökyüzünün aynadaki yansıması
    refl = sky[yh - (np.arange(yh, yw) - yh) * 4 - 1].copy()
    water_c = rgb(rng.choice(["#1a4f7a", "#14506a", "#2a3f80"]))
    refl = refl * 0.55 + water_c * 0.45
    waves = lowres_noise(nrng, yw - yh, W * 2, octaves=(40, 90, 180))
    waves = np.concatenate([waves[:, :W], waves[:, :W][:, ::-1]], 1)
    wave_rgb = (np.clip((waves - 0.55) * 4, 0, 1) ** 2)[..., None] * (rgb(sk["sun"]) * 0.8)
    # su altı
    gy = np.linspace(0, 1, H - yw, dtype=np.float32)[:, None, None]
    deep = rgb(rng.choice(["#05213a", "#062a35", "#0b1640"]))
    under = (water_c * 1.1) * (1 - gy) + deep * gy
    under = np.repeat(under, W, axis=1)
    floor_h = heights(int(total * 0.9) + W + 4, rng, 0.98, [(0.1, 150, "ridge"), (0.03, 30, "n")])
    floor, floory = render_layer(floor_h, rng, nrng, deep * 0.6, rgb("#3a6f8a"), deep, 0.35, sun_left, mist=0.2)
    corals = Image.fromarray(floor, "RGBA")
    cd = ImageDraw.Draw(corals)
    for _ in range(int(floor.shape[1] / 70)):
        cx = rng.uniform(0, floor.shape[1])
        base = floor_h[int(cx)] - floory
        cc = rgb(rng.choice(["#ff6fae", "#ffb347", "#6ff3ff", "#b388ff"]))
        for k in range(rng.randint(3, 6)):
            ang = rng.uniform(-0.6, 0.6)
            ln = rng.uniform(25, 70)
            cd.line([(cx, base + 4), (cx + math.sin(ang) * ln, base - math.cos(ang) * ln)], fill=tuple(int(v * 200) for v in cc) + (255,), width=5)
    floor = np.asarray(corals)
    rays_img = Image.new("RGB", (W, H - yw))
    rd = ImageDraw.Draw(rays_img)
    for _ in range(10):
        x0 = rng.uniform(0, W)
        rd.polygon([(x0, 0), (x0 + 40, 0), (x0 + 140, H - yw), (x0 + 60, H - yw)], fill=(36, 60, 70))
    rays = from_pil_add(rays_img.filter(ImageFilter.GaussianBlur(14)))
    fish_c = rgb(rng.choice(["#9effff", "#ffd27a", "#ff9ed2"]))
    fish_img = Image.new("RGB", (40, 22))
    fd = ImageDraw.Draw(fish_img)
    fd.ellipse([8, 4, 34, 18], fill=tuple(int(v * 255) for v in fish_c))
    fd.polygon([(10, 11), (0, 3), (0, 19)], fill=tuple(int(v * 200) for v in fish_c))
    fish = from_pil_add(blur_add(fish_img, (0, 2), (0.9, 0.6)))
    school = [(rng.uniform(-0.3, 1.5), rng.uniform(0.66, 0.9), rng.uniform(0, 6.28), rng.uniform(0.6, 1.2)) for _ in range(16)]
    bubble = glow(5, [0.7, 0.9, 1.0], 0.8, 0.7)
    spray = glow(4, [0.85, 0.95, 1.0], 1.2, 1.0)
    t_dive, t_out = dur * rng.uniform(0.26, 0.32), dur * rng.uniform(0.6, 0.66)
    drops = [(rng.uniform(-1, 1), rng.uniform(0.5, 1.2), rng.uniform(0.6, 1.4)) for _ in range(40)]
    ph = rng.uniform(0, 6)

    def lumo_path(t):
        sx = W * 0.47 + math.sin(t * 0.6 + ph) * W * 0.15
        air = H * 0.4 + math.sin(t * 1.4) * H * 0.02
        sea = H * 0.78 + math.sin(t * 1.1 + 1) * H * 0.04
        if t < t_dive:
            y = air
        elif t < t_dive + 1.1:
            y = air + (sea - air) * smooth((t - t_dive) / 1.1)
        elif t < t_out:
            y = sea
        elif t < t_out + 0.9:
            p = (t - t_out) / 0.9
            y = sea + (H * 0.33 - sea) * (1 - (1 - p) ** 2)
        else:
            y = H * 0.33 + (air - H * 0.33) * smooth((t - t_out - 0.9) / 2)
        intro = 1 - smooth(t / 1.6)
        return sx - intro * W * 0.6, y, speed * 0.9

    st = {}

    def edge(t):
        x = np.arange(W, dtype=np.float32)
        return yw + 6 * np.sin(x * 0.021 - t * 2.6) + 3 * np.sin(x * 0.057 + t * 1.9)

    def splash(frame, t, t0, x0):
        p = t - t0
        if 0 <= p < 1.4:
            for dx_, up, sp_ in drops:
                xx = x0 + dx_ * 140 * p * sp_
                yy = yw - (up * 520 * p - 900 * p * p) * sp_
                if yy < yw + 4:
                    paste(frame, spray, xx, yy, 1 - p / 1.4, add=True)
            paste(frame, glow(90, [0.8, 0.95, 1.0], 2, 0.6), x0, yw, max(0, 1 - p * 2), add=True)

    def draw(frame, t, actor, state_fn, hist):
        cam = speed * warp(t)
        paste_strip(frame, isl, isly, cam * 0.1)
        frame[yh:yw] = refl + np.roll(wave_rgb, -int(cam * 0.6) % (W * 2), axis=1)[:, :W]
        e = edge(t)
        Y = np.arange(yw - 12, H, dtype=np.float32)[:, None]
        m = np.clip(Y - e[None, :], 0, 1)[..., None]
        reg = frame[yw - 12:]
        und = np.concatenate([np.repeat(under[:1], 12, 0), under], 0)
        reg *= 1 - m
        reg += und * m
        paste(frame, rays, W / 2 + math.sin(t * 0.4) * 20, yw + (H - yw) / 2, 0.8, add=True)
        paste_strip(frame, floor, floory, cam * 0.9)
        for fx, fy, fph, fs in school:
            xx = ((fx * W * 1.8 - cam * 0.5 * fs) % (W * 1.8)) - W * 0.4
            yy = fy * H + math.sin(t * 1.5 + fph) * 18
            paste(frame, fish, xx, yy, 0.8, add=True)
        lx, ly, _ = lumo_path(t)
        if ly < yw - 30:  # yansıma
            st["refl"] = (lx, yw + (yw - ly) * 0.25)
        st["fn"]()
        under_now = ly > yw
        if under_now:
            for k in range(8):
                bt = (t * 1.3 + k * 0.37) % 1.6
                paste(frame, bubble, lx + math.sin(k * 2.1 + t * 3) * 25, ly - 30 - bt * 160, 1 - bt / 1.6, add=True)
        # su perdesi: altta kalan her şeyi maviye boyar
        tint = np.array([0.55, 0.8, 1.0], np.float32)
        reg = frame[yw - 12:]
        mm = m * 0.35
        reg *= (1 - mm) + mm * tint
        splash(frame, t, t_dive + 0.75, lumo_path(t_dive + 0.75)[0])
        splash(frame, t, t_out + 0.35, lumo_path(t_out + 0.35)[0])
        if t_out + 0.4 < t < t_out + 2.6:
            p = t - t_out - 0.4
            for k in range(10):
                paste(frame, spray, lx + (k - 5) * 7, ly + 40 + p * 300 * (0.5 + (k % 3) * 0.3), max(0, 1 - p / 1.4) * 0.8, add=True)

    return draw, lumo_path, st, {"tint_line": yw, "horizon": yh}


def story_forest(w, rng, nrng, sky, sun, sun_left, dur, warp):
    sk = SKIES[w["sky"]]
    fog_col = rgb(sk["stops"][2])
    speed = rng.uniform(170, 210)
    total = speed * dur
    leaf = [rgb(c) for c in rng.choice([("#0f3a33", "#5fd3a2"), ("#2a1440", "#c38bff"), ("#103048", "#6fc7ff"), ("#3a1430", "#ff8fc0")])]
    far_h = heights(int(total * 0.1) + W + 4, rng, 0.6, [(0.16, 280, "ridge")])
    far, fary = render_layer(far_h, rng, nrng, leaf[0], leaf[1] * 0.6 + 0.2, fog_col, 0.7, sun_left, snow=0.6)

    def tree_sprite(r, trunk_h, dark, lit, trunk_col, fog_k):
        cw, ch = int(r * 2.8), int(trunk_h + r * 1.4)
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        cx, cy = cw / 2, r * 1.2
        tw = r * 0.22
        xs = np.linspace(-1, 1, max(2, int(tw * 2)), dtype=np.float32)
        shade = np.clip(0.45 + 0.55 * (-xs * 0.7 + np.sqrt(np.clip(1 - xs * xs, 0, 1)) * 0.6), 0.15, 1)
        tc = np.asarray(trunk_col, np.float32)
        col = (tc[None, :] * shade[:, None])
        col = col * (1 - fog_k) + fog_col * fog_k
        trunk = np.repeat((np.concatenate([np.clip(col, 0, 1), np.ones((len(xs), 1), np.float32)], 1) * 255).astype(np.uint8)[None], int(ch - cy), 0)
        img.alpha_composite(Image.fromarray(trunk, "RGBA"), (int(cx - tw), int(cy)))
        balls = [(rng.uniform(-0.55, 0.55) * r, rng.uniform(-0.45, 0.4) * r, rng.uniform(0.42, 0.68) * r) for _ in range(7)]
        balls.sort(key=lambda b_: -b_[1])
        for bx, by, br in balls:
            mix = rng.uniform(0.3, 1.0)
            c = np.asarray(dark) * (1 - mix) + np.asarray(lit) * mix
            c = c * (1 - fog_k) + fog_col * fog_k
            ball = sphere(int(br), c, rng, bands=False)
            arr = np.asarray(ball, np.float32)
            tex = 0.8 + 0.4 * noise2d(nrng, arr.shape[0], arr.shape[1], (14, 6, 3))
            arr[..., :3] = np.clip(arr[..., :3] * tex[..., None], 0, 255)
            ball = Image.fromarray(arr.astype(np.uint8), "RGBA")
            img.alpha_composite(ball, (int(cx + bx - ball.width / 2), int(cy + by - ball.height / 2)))
        return img, cx, cy

    def tree_strip(width, base, rmin, rmax, tmin, tmax, fog_k, scale_lit=1.0):
        strip = Image.new("RGBA", (width, H), (0, 0, 0, 0))
        trees = []
        x = rng.uniform(0, rmax)
        while x < width + rmax:
            r = rng.uniform(rmin, rmax)
            th = rng.uniform(tmin, tmax)
            im, tcx, tcy = tree_sprite(r, th, leaf[0], leaf[1] * scale_lit, leaf[0] * 0.5 + 0.08, fog_k)
            top = base * H - im.height
            strip.alpha_composite(im, (int(x - tcx), int(top))) if top > -im.height and int(x - tcx) < width else None
            trees.append((x, top + tcy, r))
            x += r * rng.uniform(1.3, 2.0)
        return np.asarray(strip), trees

    mid, _ = tree_strip(int(total * 0.4) + W + 4, 0.88, 40, 65, 230, 380, 0.45, 0.8)
    midy = 0
    near_par = 0.85
    near, trees = tree_strip(int(total * near_par) + W + 4, 1.0, 75, 115, 420, 640, 0.0)
    neary = 0
    fruit_c = rgb(rng.choice(["#ffd25a", "#ff7ab8", "#7affd8"]))
    fruit_sp = from_pil(sphere(17, fruit_c * 0.9 + 0.1, rng, bands=False))
    fruit_glow = glow(50, fruit_c, 2.0, 0.9)
    fruits = []
    last = -999.0
    for x, cy, r in trees:
        fy = cy + r * rng.uniform(0.0, 0.5)
        if x - last > 200 and H * 0.3 < fy < H * 0.68 and x > W * 0.7:
            fruits.append((x + rng.uniform(-r * 0.5, r * 0.5), fy))
            last = x
    fg_h = heights(int(total * 1.3) + W + 4, rng, 1.0, [(0.06, 60, "n"), (0.05, 25, "n")])
    fg, fgy = render_layer(fg_h, rng, nrng, leaf[0] * 0.25, leaf[0] * 0.6, fog_col, 0.0, sun_left, mist=0.0, tex_amt=0.6)
    fg = np.asarray(Image.fromarray(fg, "RGBA").filter(ImageFilter.GaussianBlur(3)))
    rays = god_rays(sun, rgb(sk["sun"]), rng)
    motes = [(rng.random() * W, rng.random() * H, rng.uniform(0, 6.28)) for _ in range(40)]
    mote = glow(4, fruit_c * 0.5 + 0.5, 1.5, 0.8)
    spark = glow(10, [1, 0.95, 0.8], 1.4, 1.0)
    ph = rng.uniform(0, 6)
    lumo_sx = W * 0.4

    def lumo_path(t):
        cam = speed * warp(t)
        sx = lumo_sx + math.sin(t * 0.8 + ph) * 70
        wx = cam * near_par + sx
        y = H * 0.45
        if fruits:
            if wx <= fruits[0][0]:
                x1, y1 = fruits[0]
                y = H * 0.45 + (y1 - H * 0.45) * smooth(1 - (x1 - wx) / 300)
            elif wx >= fruits[-1][0]:
                y = fruits[-1][1] + (H * 0.42 - fruits[-1][1]) * smooth((wx - fruits[-1][0]) / 300)
            else:
                for (x0, y0), (x1, y1) in zip(fruits, fruits[1:]):
                    if x0 <= wx < x1:
                        s = (wx - x0) / (x1 - x0)
                        y = y0 + (y1 - y0) * smooth(s) - math.sin(math.pi * s) * 70
                        break
        intro = 1 - smooth(t / 1.6)
        return sx - intro * W * 0.6, y, speed * near_par

    st = {"collected": []}

    def draw(frame, t, actor, state_fn, hist):
        cam = speed * warp(t)
        paste_strip(frame, far, fary, cam * 0.1)
        paste(frame, rays, W / 2, H / 2, 0.8 + 0.2 * math.sin(t * 0.5), add=True)
        paste_strip(frame, mid, midy, cam * 0.4)
        paste_strip(frame, near, neary, cam * near_par)
        lx, ly, _ = lumo_path(t)
        wx = cam * near_par + lx
        got = 0
        for fx, fy in fruits:
            sx = fx - cam * near_par
            if wx >= fx:
                got += 1
                p = (wx - fx) / (speed * near_par)
                if p < 0.35:
                    q = p / 0.35
                    paste(frame, fruit_sp, sx + (lx - sx) * q, fy + (ly - fy) * q, 1 - q)
                if p < 1.0:
                    for k in range(8):
                        a = k * 0.785 + t
                        paste(frame, spark, lx + math.cos(a) * (40 + p * 90), ly + math.sin(a) * (40 + p * 90), 1 - p, add=True)
                continue
            if -40 < sx < W + 40:
                bob = math.sin(t * 2 + fx) * 4
                paste(frame, fruit_glow, sx, fy + bob, 0.8 + 0.2 * math.sin(t * 3 + fx), add=True)
                paste(frame, fruit_sp, sx, fy + bob)
        st["got"] = got
        st["fn"]()
        for x, y, mph in motes:
            paste(frame, mote, (x - cam * 0.6) % W, (y + math.sin(t + mph) * 20) % H, 0.4 + 0.4 * math.sin(t * 2 + mph), add=True)
        paste_strip(frame, fg, fgy, cam * 1.3)

    def happy(t):
        lx, _, _ = lumo_path(t)
        wx = speed * warp(t) * near_par + lx
        return any(0 <= (wx - fx) / (speed * near_par) < 1.1 for fx, _ in fruits)

    return draw, lumo_path, st, {"happy": happy, "fruits": fruits}


def story_escape(w, rng, nrng, sky, sun, sun_left, dur, warp):
    sk = SKIES[w["sky"]]
    fog_col = rgb(sk["stops"][2])
    speed = rng.uniform(320, 380)
    total = speed * dur
    sand = [rgb(c) for c in rng.choice([("#3a1410", "#e0784a"), ("#2a1630", "#d47aa0"), ("#3a2410", "#e8a65a")])]
    cfg = [(0.08, 0.62, [(0.12, 260, "mesa"), (0.02, 50, "n")], 0.65),
           (0.25, 0.7, [(0.14, 220, "mesa"), (0.02, 40, "n")], 0.4),
           (0.6, 0.8, [(0.15, 200, "mesa"), (0.02, 30, "n")], 0.15),
           (1.0, 0.9, [(0.05, 120, "n"), (0.02, 30, "n")], 0.0)]
    layers = []
    for par, base, parts, fog in cfg:
        h = heights(int(total * par) + W + 4, rng, base, parts)
        strip, y0 = render_layer(h, rng, nrng, sand[0], sand[1], fog_col, fog, sun_left, rim=rgb(sk["sun"]) * 0.5, tex_amt=0.35)
        layers.append((par, strip, y0, h))
    ground = layers[3][3]
    meteor_img = Image.new("RGB", (300, 300))
    md = ImageDraw.Draw(meteor_img)
    for k in range(130):
        v = int(255 * (1 - k / 130) ** 1.3)
        md.line([(150 + k, 150), (151 + k, 150)], fill=(v, int(v * 0.7), int(v * 0.35)), width=max(1, int(9 * (1 - k / 130))))
    meteor_base = blur_add(meteor_img, (0, 3, 10), (1, 0.8, 0.7))
    head = glow(40, [1, 0.85, 0.6], 1.5, 1.3)
    flash = glow(160, [1, 0.7, 0.4], 2.0, 0.9)
    dust = glow(90, sand[1] * 0.6 + 0.2, 1.5, 0.6)
    ang = rng.uniform(55, 70)
    msp = from_pil_add(meteor_base.rotate(ang, resample=Image.BILINEAR))
    meteors = []
    tt = 1.2
    while tt < dur - 1.5:
        meteors.append((tt, rng.uniform(0.15, 1.1)))
        tt += rng.uniform(0.55, 1.1)
    ph = rng.uniform(0, 6)

    def lumo_path(t):
        sx = W * 0.45 + math.sin(t * 0.9 + ph) * W * 0.17
        y = H * 0.45 + math.sin(t * 1.9 + ph) * H * 0.07 + math.sin(t * 3.1) * H * 0.02
        intro = 1 - smooth(t / 1.3)
        return sx - intro * W * 0.6, y, speed * 0.85

    def meteor_pos(t0, fx, t):
        p = (t - t0) / 1.0
        cam = speed * warp(t)
        gx = fx * W + speed * warp(t0) * 0.6        # çarpma noktası (ön kanyon katmanında)
        gx_s = gx - cam * 0.6
        gi = int(min(max(gx, 0), len(layers[2][3]) - 1))
        gy = layers[2][3][gi]
        sx = gx_s + math.cos(math.radians(ang)) * 900 * (1 - p)
        sy = gy - math.sin(math.radians(ang)) * 900 * (1 - p)
        return p, sx, sy, gx_s, gy

    st = {}

    def draw(frame, t, actor, state_fn, hist):
        cam = speed * warp(t)
        for i, (par, strip, y0, _) in enumerate(layers):
            paste_strip(frame, strip, y0, cam * par)
            if i == 2:
                for t0, fx in meteors:
                    p, sx, sy, gx, gy = meteor_pos(t0, fx, t)
                    if 0 <= p < 1:
                        paste(frame, msp, sx, sy, 1, add=True)
                        paste(frame, head, sx, sy, 1, add=True)
                    elif 1 <= p < 2.6:
                        q = p - 1
                        paste(frame, flash, gx, gy, max(0, 1 - q * 2.5), add=True)
                        paste(frame, dust, gx, gy - q * 40, max(0, 0.9 - q * 0.6))
            if i == 2:
                st["fn"]()
        for k in range(12):  # hız çizgileri
            yy = (k * 97 + 13) % H
            xx = W - ((t * 1400 + k * 210) % (W * 1.6))
            frame[yy:yy + 2, max(0, int(xx)):max(0, int(xx) + 90)] += 0.12

    def scared(t):
        return any(0.3 < (t - t0) < 1.6 for t0, _ in meteors)

    return draw, lumo_path, st, {"scared": scared}


STORIES = {"mountains": story_mountains, "ocean": story_ocean, "forest": story_forest, "escape": story_escape}


# ------------------------------------------------------------------ ana çizim
MOVES = {"loop": 1.5, "roll": 1.0, "flip": 1.1, "dash": 1.7, "swoop": 1.9, "zoom": 2.0}


def plan_moves(rng: random.Random, dur: float, busy) -> list:
    moves, t = [], rng.uniform(1.4, 2.0)
    kinds = list(MOVES)
    last = None
    while t < dur - 2.8:
        k = rng.choice([x for x in kinds if x != last])
        d = MOVES[k]
        if not any(t < b1 and t + d > b0 for b0, b1 in busy):
            moves.append((t, d, k))
            last = k
            t += d + rng.uniform(0.25, 0.9)
        else:
            t += 0.3
    return moves


def move_offset(moves, t):
    dx = dy = spin = boost = 0.0
    sc = 1.0
    for t0, d, k in moves:
        p = (t - t0) / d
        if not 0 <= p <= 1:
            continue
        e, b = smooth(p), math.sin(math.pi * p)
        if k == "loop":
            a = 2 * math.pi * e
            dx, dy, spin = 150 * math.sin(a), -150 * (1 - math.cos(a)), 360 * e
        elif k == "roll":
            spin, dy = -360 * e, -50 * b
        elif k == "flip":
            spin, dy = 360 * e, -130 * b
        elif k == "dash":
            dx, sc, boost = W * 0.28 * b, 1 + 0.12 * b, 1.5 * b
        elif k == "swoop":
            dy, dx = H * 0.2 * math.sin(2 * math.pi * p), -50 * b
        elif k == "zoom":
            sc, dy = 1 + 0.75 * b, H * 0.04 * b
    return dx, dy, spin, sc, boost


def render_adventure(w: dict, music_wav: str, out_mp4: str, preview_png: str | None = None) -> str:
    rng = random.Random(w["seed"])
    nrng = np.random.default_rng(w["seed"] % (2**32))
    dur, lang = float(w["duration"]), w["lang"]
    sun_left = rng.random() < 0.5
    sky, sun = build_sky(SKIES[w["sky"]], rng, nrng, sun_left)
    mrng = random.Random(w["seed"] ^ 0xA11CE)
    busy0 = []
    if w["story"] == "ocean":  # dalış/çıkış anlarında takla atmasın
        busy0 = [(dur * 0.24, dur * 0.4), (dur * 0.58, dur * 0.75)]
    moves = plan_moves(mrng, dur, busy0)
    grid = np.arange(-3, dur + 3, 1 / 120)
    rate = 1 + np.array([move_offset(moves, g)[4] for g in grid])
    wv = np.cumsum(rate) / 120
    wv -= np.interp(0, grid, wv)

    def warp(t):
        return float(np.interp(t, grid, wv))

    draw, path, st, extra = STORIES[w["story"]](w, rng, nrng, sky, sun, sun_left, dur, warp)
    rim_c = rgb(SKIES[w["sky"]]["stops"][1]) * 0.5 + 0.5
    actor = Actor(rim_c)
    nova = Actor(rim_c, "nova", 54)
    LAG = 0.38
    vig = vignette()
    T = TEXT[lang]
    hook = text_layer([w["hook_text"]], [50], [(255, 255, 255, 255)], H * 0.15)
    card = text_layer([f"{T['world']} #{w['number']}", w["place"]], [26, 46], [(255, 205, 120, 255), (255, 255, 255, 255)], H * 0.83)
    end = text_layer([T["next"], T["follow"]], [44, 30], [(255, 255, 255, 255), (255, 205, 120, 255)], H * 0.16)
    counter = {}

    def full(t):
        x, y, bv = path(t)
        dx, dy, spin, sc, boost = move_offset(moves, t)
        x = min(max(x + dx, W * 0.1), W * 0.9)
        y = min(max(y + dy, H * 0.2), H * 0.86)
        return x, y, bv, spin, sc, boost

    def nova_pos(t):
        """Nova, Lumo'nun biraz gerisinden aynı yolu izler; kendi küçük salınımları da var."""
        x, y, bv, spin, sc, boost = full(t - LAG)
        x = x - bv * (warp(t) - warp(t - LAG)) * 0.35 - 70 + math.sin(t * 1.3 + 1) * 45
        y = y + 55 + math.sin(t * 1.7) * 35
        return min(max(x, W * 0.08), W * 0.92), min(max(y, H * 0.2), H * 0.88), bv, spin, sc * 0.95, boost

    nframes = int(dur * FPS)
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", music_wav, "-vf", "scale=1080:1920:flags=lanczos", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-pix_fmt", "yuv420p", "-profile:v", "high", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-flags", "+cgop",
           "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart", out_mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for fi in range(nframes):
            t = fi / FPS
            frame = sky.copy()
            x, y, bv, spin, sc, boost = full(t)
            x2, y2, *_ = full(t + 1 / FPS)
            r_now = (warp(t + 1 / FPS) - warp(t)) * FPS
            vx = (x2 - x) * FPS + bv * r_now
            vy = (y2 - y) * FPS
            hist = []
            for k in range(1, 10):
                hx, hy, *_ = full(t - k * 0.045)
                hist.append((hx - bv * (warp(t) - warp(t - k * 0.045)), hy))
            if extra.get("happy") and extra["happy"](t):
                stt = "happy"
            elif (extra.get("scared") and extra["scared"](t)) or boost > 0.6 or sc > 1.45:
                stt = blink_state(t, "wow")
            elif spin:
                stt = "happy"
            else:
                stt = blink_state(t)
            tint = [0.7, 0.88, 1.0] if ("tint_line" in extra and y > extra["tint_line"]) else None
            nx, ny, _, nspin, nsc, _ = nova_pos(t)
            nx2, ny2, *_ = nova_pos(t + 1 / FPS)
            nvx, nvy = (nx2 - nx) * FPS + bv * r_now, (ny2 - ny) * FPS
            nhist = []
            for k in range(1, 9):
                hx, hy, *_ = nova_pos(t - k * 0.045)
                nhist.append((hx - bv * (warp(t) - warp(t - k * 0.045)), hy))
            nstt = "happy" if stt == "happy" else ("wow" if stt == "wow" else blink_state(t + 1.3))
            ntint = [0.7, 0.88, 1.0] if ("tint_line" in extra and ny > extra["tint_line"]) else None

            def lumo_fn():
                if "refl" in st and y < extra.get("tint_line", 0) - 30:
                    st.pop("refl")
                    img = actor.l.states[stt].transpose(Image.FLIP_TOP_BOTTOM)
                    hz_ = extra["horizon"]
                    ty_ = min(hz_ + (hz_ - y) * 0.45 + 40, extra["tint_line"] - 40)
                    paste(frame, from_pil(img.resize((int(img.width * 0.8), int(img.height * 0.55)))), x, ty_, 0.28)
                if nsc <= sc:
                    nova.draw(frame, t + 0.7, nx, ny, nvx, nvy, nstt, nhist, ntint, spin=nspin, scale=nsc)
                actor.draw(frame, t, x, y, vx, vy, stt, hist, tint, spin=spin, scale=sc)
                if nsc > sc:
                    nova.draw(frame, t + 0.7, nx, ny, nvx, nvy, nstt, nhist, ntint, spin=nspin, scale=nsc)
            st["fn"] = lumo_fn
            draw(frame, t, actor, None, hist)
            if boost > 0.15 or w["story"] == "escape":  # hız çizgileri
                k_ = min(1.0, boost) if w["story"] != "escape" else 1.0
                for j in range(14):
                    yy = int((j * 97 + 13) % H)
                    xx = W - ((t * 1600 + j * 230) % (W * 1.7))
                    x0_ = max(0, int(xx))
                    frame[yy:yy + 2, x0_:x0_ + 110] += 0.14 * k_
            frame *= vig
            a = window(t, 0.15, 3.8)
            if a:
                paste(frame, hook, W / 2, H / 2, a)
            a = window(t, 4.2, 9.5)
            if a:
                paste(frame, card, W / 2, H / 2, a)
            g = st.get("got", 0)
            if g and extra.get("happy") and extra["happy"](t):
                if g not in counter:
                    counter[g] = text_layer([f"+{g}"], [62], [(255, 220, 120, 255)], H * 0.5)
                paste(frame, counter[g], x, y - 130, 0.9)
            a = window(t, dur - 3.4, dur + 1)
            if a:
                paste(frame, end, W / 2, H / 2, a)
            out = (np.clip(frame, 0, 1) * 255).astype(np.uint8)
            proc.stdin.write(out.tobytes())
            if preview_png and fi == int(nframes * 0.45):
                Image.fromarray(out).save(preview_png)
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("ffmpeg hata verdi")
    finally:
        if proc.poll() is None:
            proc.kill()
    return out_mp4
