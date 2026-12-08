"""Lumo Short'larını sıfırdan çizer (numpy + Pillow) ve ffmpeg ile MP4'e çevirir.

Hiçbir stok görüntü kullanılmaz: gökyüzü, sahne, karakter ve yazılar her video için tohumdan üretilir.
Çizim 720x1280'de yapılır, ffmpeg 1080x1920'ye büyütür.
"""
from __future__ import annotations

import math
import os
import random
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from bot.world import HOOKS, TEXT

W, H, FPS = 720, 1280, 30
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = os.path.join(ROOT, "fonts", "Poppins-Bold.ttf")
GOLD = np.array([1.0, 0.78, 0.42], np.float32)


# ---------------------------------------------------------------- yardımcılar
def rgb(h: str) -> np.ndarray:
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


class Sprite:
    """rgb: ön-çarpılmış renk (h,w,3), a: opaklık (h,w,1)."""
    __slots__ = ("rgb", "a")

    def __init__(self, rgb_, a=None):
        self.rgb = rgb_.astype(np.float32)
        self.a = None if a is None else a.astype(np.float32)


def from_pil(img: Image.Image) -> Sprite:
    arr = np.asarray(img.convert("RGBA"), np.float32) / 255
    a = arr[..., 3:4]
    return Sprite(arr[..., :3] * a, a)


def from_pil_add(img: Image.Image, gain: float = 1.0) -> Sprite:
    return Sprite(np.asarray(img.convert("RGB"), np.float32) / 255 * gain)


def paste(frame: np.ndarray, sp: Sprite, cx: float, cy: float, k: float = 1.0, add: bool = False) -> None:
    h, w = sp.rgb.shape[:2]
    x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
    fx0, fy0, fx1, fy1 = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if fx1 <= fx0 or fy1 <= fy0 or k <= 0:
        return
    sx0, sy0 = fx0 - x0, fy0 - y0
    src = sp.rgb[sy0:sy0 + fy1 - fy0, sx0:sx0 + fx1 - fx0]
    reg = frame[fy0:fy1, fx0:fx1]
    if add or sp.a is None:
        reg += src * k
    else:
        a = sp.a[sy0:sy0 + fy1 - fy0, sx0:sx0 + fx1 - fx0] * k
        reg *= 1 - a
        reg += src * k


def glow(radius: float, color, power: float = 2.0, gain: float = 1.0) -> Sprite:
    n = int(radius) * 2 + 1
    y, x = np.mgrid[:n, :n] - n // 2
    v = np.clip(1 - np.sqrt(x * x + y * y) / radius, 0, 1) ** power
    return Sprite(v[..., None] * np.asarray(color, np.float32) * gain)


def blur_add(img: Image.Image, radii=(0, 3, 14), gains=(1.0, 0.8, 0.6)) -> Image.Image:
    """Keskin + yumuşak + geniş parıltı katmanlarını toplar (ışık efekti)."""
    acc = np.zeros((img.height, img.width, 3), np.float32)
    for r_, g in zip(radii, gains):
        src = img if r_ == 0 else img.filter(ImageFilter.GaussianBlur(r_))
        acc += np.asarray(src.convert("RGB"), np.float32) * g
    return Image.fromarray(np.clip(acc, 0, 255).astype(np.uint8))


def lowres_noise(rng: np.random.Generator, h: int, w: int, octaves=(4, 8, 16, 32)) -> np.ndarray:
    out = np.zeros((h, w), np.float32)
    amp, tot = 1.0, 0.0
    for o in octaves:
        small = rng.random((o * h // w + 2, o + 2)).astype(np.float32)
        img = Image.fromarray((small * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC)
        out += np.asarray(img, np.float32) / 255 * amp
        tot += amp
        amp *= 0.55
    return out / tot


def sphere(radius: int, base, rng: random.Random, bands: bool = True) -> Image.Image:
    n = radius * 2 + 4
    y, x = (np.mgrid[:n, :n] - n / 2 + 0.5) / radius
    d2 = x * x + y * y
    z = np.sqrt(np.clip(1 - d2, 0, 1))
    light = np.clip(-0.55 * x - 0.6 * y + 0.58 * z, 0, 1) ** 0.9
    col = np.asarray(base, np.float32)
    tex = np.ones_like(x)
    if bands:
        f, ph = rng.uniform(5, 11), rng.uniform(0, 6)
        tex = 0.78 + 0.22 * np.sin(y * f * 3.14 + np.sin(x * 3 + ph) * 0.6 + ph)
    c = col[None, None] * (0.12 + 0.95 * light[..., None]) * tex[..., None]
    rim = np.clip((np.sqrt(d2) - 0.8) / 0.2, 0, 1) * (light > 0.05)
    c += rim[..., None] * col * 0.35
    a = np.clip((1 - np.sqrt(d2)) * radius, 0, 1)
    arr = np.concatenate([np.clip(c, 0, 1), a[..., None]], -1)
    return Image.fromarray((arr * 255).astype(np.uint8), "RGBA")


def text_layer(lines, sizes, colors, y_center: float, gap: int = 10) -> Sprite:
    """Ortalanmış, gölgeli yazı katmanı (tam ekran sprite)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    blocks = []
    for text, size, color in zip(lines, sizes, colors):
        font = ImageFont.truetype(FONT, size)
        words, rows, cur = text.split(), [], ""
        for wd in words:
            test = (cur + " " + wd).strip()
            if d.textlength(test, font=font) > W * 0.84 and cur:
                rows.append(cur)
                cur = wd
            else:
                cur = test
        rows.append(cur)
        for row in rows:
            blocks.append((row, font, color, int(size * 1.18)))
    total = sum(b[3] for b in blocks) + gap * (len(lines) - 1)
    y = y_center - total / 2
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for row, font, color, lh in blocks:
        tw = d.textlength(row, font=font)
        x = (W - tw) / 2
        sd.text((x, y + 3), row, font=font, fill=(0, 0, 0, 220))
        d.text((x, y), row, font=font, fill=color)
        y += lh + (gap if lh else 0)
    shadow = shadow.filter(ImageFilter.GaussianBlur(9))
    return from_pil(Image.alpha_composite(shadow, img))


def window(t: float, a: float, b: float, f: float = 0.35) -> float:
    return max(0.0, min(1.0, (t - a) / f, (b - t) / f))


# ---------------------------------------------------------------- arka plan
def build_background(w: dict, rng: random.Random, nrng: np.random.Generator, neb_gain: float):
    BW, BH = int(W * 1.3), int(H * 1.3)
    pal = w["palette"]
    top, bot = rgb(pal["top"]), rgb(pal["bottom"])
    g = np.linspace(0, 1, BH, dtype=np.float32)[:, None, None]
    bg = top * (1 - g) + bot * g
    bg = np.repeat(bg, BW, axis=1)

    # nebula bulutları: küçük boyutta çiz, bulanıklaştır, büyüt
    sw, sh = BW // 4, BH // 4
    neb = Image.new("RGB", (sw, sh))
    nd = ImageDraw.Draw(neb)
    for _ in range(rng.randint(6, 10)):
        c = rgb(rng.choice(pal["neb"]))
        rad = rng.uniform(0.15, 0.4) * sw
        x, y = rng.uniform(0, sw), rng.uniform(0, sh * 0.85)
        a = rng.uniform(0.35, 0.8)
        nd.ellipse([x - rad, y - rad * rng.uniform(0.5, 1), x + rad, y + rad], fill=tuple(int(v * 255 * a) for v in c))
    neb = neb.filter(ImageFilter.GaussianBlur(sw * 0.09)).resize((BW, BH), Image.BICUBIC)
    nebf = np.asarray(neb, np.float32) / 255
    detail = lowres_noise(nrng, BH, BW)
    nebf *= (0.25 + 1.3 * detail ** 1.6)[..., None]
    bg += nebf * neb_gain

    # sabit sönük yıldızlar
    n = 1600
    xs, ys = nrng.integers(0, BW, n), nrng.integers(0, BH, n)
    br = nrng.random(n).astype(np.float32) ** 2.2 * 0.8 + 0.08
    tint = 0.85 + 0.15 * nrng.random((n, 3)).astype(np.float32)
    np.add.at(bg, (ys, xs), br[:, None] * tint)
    big = nrng.random(n) < 0.06
    np.add.at(bg, (np.clip(ys[big] + 1, 0, BH - 1), xs[big]), br[big, None] * 0.5)
    np.add.at(bg, (ys[big], np.clip(xs[big] + 1, 0, BW - 1)), br[big, None] * 0.5)

    # vinyet (kenarları karart) ekran boyutunda ayrı
    return np.clip(bg, 0, 1.4)


def vignette() -> np.ndarray:
    y, x = np.mgrid[:H, :W].astype(np.float32)
    d = np.sqrt(((x - W / 2) / (W * 0.62)) ** 2 + ((y - H * 0.5) / (H * 0.62)) ** 2)
    return (1 - 0.5 * np.clip(d - 0.55, 0, 1) ** 1.4)[..., None].astype(np.float32)


# ---------------------------------------------------------------- Lumo
class Lumo:
    KINDS = {
        "lumo": {"stops": [(1, .99, .94), (1, .88, .56), (1, .67, .37), (.98, .52, .32)], "glow": GOLD,
                 "tail": (255, 205, 120), "hand": (255, 196, 112, 255), "hand2": (255, 236, 190, 255)},
        "nova": {"stops": [(1, .97, 1), (.99, .8, .95), (.9, .58, .95), (.74, .44, .92)], "glow": np.array([1.0, 0.6, 0.9], np.float32),
                 "tail": (255, 140, 220), "hand": (240, 160, 235, 255), "hand2": (255, 225, 250, 255)},
    }

    def __init__(self, R: int, rim_color, kind: str = "lumo"):
        self.R = R
        self.kind = kind
        self.K = self.KINDS[kind]
        self.states = {s: self._body(s, rim_color) for s in ("open", "half", "closed", "wow", "happy")}
        self.tails = [self._tail(i / 12) for i in range(12)]
        self.glow = glow(R * 3.2, self.K["glow"], 2.4, 0.42)
        self.trail = glow(R * 0.42, self.K["glow"], 1.6, 0.5)
        self.star_glow = glow(R * 0.9, [1, 0.95, 0.7], 2.2, 0.9)
        self.spark = glow(R * 0.22, [1, 0.97, 0.85], 1.4, 1.0)

    def _body(self, state: str, rim_color) -> Image.Image:
        R, k = self.R, 3
        cw, ch = int(R * 3.0), int(R * 3.7)
        cx, cy = cw / 2, R * 2.0  # gövde merkezi (üstte anten payı)
        S = k
        y, x = np.mgrid[:ch * S, :cw * S].astype(np.float32) / S
        dx, dy = (x - cx) / 1.04, (y - cy) / 0.98
        d = np.sqrt(dx * dx + dy * dy)
        hl = np.sqrt((x - cx + 0.32 * R) ** 2 + (y - cy + 0.38 * R) ** 2) / (1.5 * R)
        xp = [0, 0.42, 0.82, 1.2]
        cs = self.K["stops"]
        col = np.stack([np.interp(hl, xp, [c[i] for c in cs]) for i in range(3)], -1).astype(np.float32)
        rim = np.clip((d / R - 0.8) / 0.2, 0, 1) * np.clip((dx * 0.6 + dy * 0.55) / R, 0, 1)
        col = col * (1 - rim[..., None] * 0.5) + rim[..., None] * np.asarray(rim_color) * 0.55
        a = np.clip((R - d) * S / 1.5, 0, 1)
        body = Image.fromarray((np.concatenate([np.clip(col, 0, 1), a[..., None]], -1) * 255).astype(np.uint8), "RGBA")

        def P(px, py):
            return ((cx + px * R) * S, (cy + py * R) * S)

        def E(px, py, rx, ry):
            (a0, b0), (a1, b1) = P(px - rx, py - ry), P(px + rx, py + ry)
            return [a0, b0, a1, b1]

        feat = Image.new("RGBA", body.size, (0, 0, 0, 0))
        fd = ImageDraw.Draw(feat)
        # eller
        for sx in (-1, 1):
            fd.ellipse(E(sx * 1.0, 0.38, 0.17, 0.17), fill=self.K["hand"])
            fd.ellipse(E(sx * 1.0 - 0.04 * sx, 0.33, 0.07, 0.06), fill=self.K["hand2"])
        # anten
        if self.kind == "nova":
            pts = [P(-0.05 - 0.25 * t * t, -0.92 - 0.6 * t + 0.1 * t * t) for t in np.linspace(0, 1, 16)]
            fd.line(pts, fill=(240, 150, 230, 255), width=int(0.06 * R * S), joint="curve")
            bx, by = P(0.42, -0.82)
            bw = 0.26 * R * S
            fd.polygon([(bx, by), (bx - bw, by - bw * 0.65), (bx - bw, by + bw * 0.65)], fill=(255, 92, 170, 255))
            fd.polygon([(bx, by), (bx + bw, by - bw * 0.65), (bx + bw, by + bw * 0.65)], fill=(255, 92, 170, 255))
            fd.ellipse([bx - bw * 0.28, by - bw * 0.28, bx + bw * 0.28, by + bw * 0.28], fill=(255, 190, 225, 255))
        else:
            pts = [P(0.05 + 0.33 * t * t, -0.92 - 0.78 * t + 0.1 * t * t) for t in np.linspace(0, 1, 16)]
            fd.line(pts, fill=(255, 206, 120, 255), width=int(0.075 * R * S), joint="curve")
        tx, ty = pts[-1]
        rs = 0.22 * R * S
        star = []
        for i in range(8):
            ang = -math.pi / 2 + i * math.pi / 4
            rr = rs if i % 2 == 0 else rs * 0.4
            star.append((tx + math.cos(ang) * rr, ty + math.sin(ang) * rr))
        fd.polygon(star, fill=(255, 248, 205, 255))
        self.tip = ((tx / S - cx) / R, (ty / S - cy) / R)
        # yanaklar (bulanık)
        cheek = Image.new("RGBA", body.size, (0, 0, 0, 0))
        cd = ImageDraw.Draw(cheek)
        for sx in (-1, 1):
            cd.ellipse(E(sx * 0.6, 0.25, 0.16, 0.1), fill=(255, 110, 160, 150))
        cheek = cheek.filter(ImageFilter.GaussianBlur(0.05 * R * S))
        # gözler
        dark = (42, 22, 64, 255)
        for sx in (-1, 1):
            ex, ey = sx * 0.36, -0.06
            if state == "closed":
                fd.arc(E(ex, ey - 0.02, 0.15, 0.1), 20, 160, fill=dark, width=int(0.055 * R * S))
                continue
            if state == "happy":
                fd.arc(E(ex, ey + 0.06, 0.15, 0.14), 200, 340, fill=dark, width=int(0.065 * R * S))
                continue
            sc = 1.15 if state == "wow" else 1.0
            ry = 0.235 * sc * (0.45 if state == "half" else 1)
            fd.ellipse(E(ex, ey + (0.1 if state == "half" else 0), 0.165 * sc, ry), fill=dark)
            if self.kind == "nova" and state != "half":
                for k in range(3):  # kirpikler
                    a0 = math.radians(200 + k * 22) if sx < 0 else math.radians(340 - k * 22)
                    x0_ = ex + math.cos(a0) * 0.16 * sc
                    y0_ = ey + math.sin(a0) * 0.23 * sc
                    fd.line([P(x0_, y0_), P(x0_ + math.cos(a0) * 0.09, y0_ + math.sin(a0) * 0.09)], fill=dark, width=int(0.03 * R * S))
            if state != "half":
                fd.ellipse(E(ex - 0.055, ey - 0.09, 0.07, 0.07), fill=(255, 255, 255, 255))
                fd.ellipse(E(ex + 0.05, ey + 0.08, 0.032, 0.032), fill=(255, 255, 255, 230))
        # ağız
        if state == "wow":
            fd.ellipse(E(0, 0.26, 0.075, 0.09), fill=dark)
        elif state == "happy":
            fd.pieslice(E(0, 0.16, 0.17, 0.16), 0, 180, fill=dark)
            fd.pieslice(E(0, 0.25, 0.08, 0.05), 0, 180, fill=(255, 120, 150, 255))
        else:
            fd.arc(E(0, 0.14, 0.14, 0.12), 25, 155, fill=dark, width=int(0.05 * R * S))
        out = Image.alpha_composite(Image.alpha_composite(body, cheek), feat)
        self.anchor = (cx, cy)
        return out.resize((cw, ch), Image.LANCZOS)

    def _tail(self, phase: float) -> Sprite:
        R, S = self.R, 2
        cw, ch = int(R * 3.0), int(R * 4.2)
        img = Image.new("RGB", (cw * S, ch * S))
        d = ImageDraw.Draw(img)
        for i in (-1, 0, 1):
            for j in range(40, -1, -1):
                s = j / 40
                x = cw / 2 + i * 0.34 * R * (1 - s * 0.3) + math.sin(phase * 6.283 + s * 4 + i * 1.7) * 0.3 * R * s
                y = R * 0.15 + s * 3.6 * R
                rad = 0.2 * R * (1 - s) ** 1.2 + 1
                b = (1 - s) ** 1.4 * (0.85 if i else 1.0)
                tc_ = self.K["tail"]
                c = (int(tc_[0] * b), int(tc_[1] * b), int(tc_[2] * b))
                d.ellipse([(x - rad) * S, (y - rad) * S, (x + rad) * S, (y + rad) * S], fill=c)
        img = img.resize((cw, ch), Image.LANCZOS)
        return from_pil_add(blur_add(img, (0, 2, 9), (0.55, 0.5, 0.6)))

    @staticmethod
    def pos(t: float, ph: float):
        e = 1 - (1 - min(1.0, max(t, 0) / 2.0)) ** 3
        x = W * 0.5 + math.sin(t * 0.55 + ph) * W * 0.15 + math.sin(t * 1.3) * W * 0.02
        y = H * 0.53 + math.sin(t * 0.9) * H * 0.022 + (1 - e) * H * 0.62
        return x, y

    def draw(self, frame, t, dur, ph):
        R = self.R
        x, y = self.pos(t, ph)
        xp, _ = self.pos(t - 0.05, ph)
        tilt = max(-14.0, min(14.0, -(x - xp) / 0.05 * 0.09))
        # iz parçacıkları
        for k in range(1, 11):
            px, py = self.pos(t - k * 0.065, ph)
            paste(frame, self.trail, px + math.sin(k * 1.7 + t * 3) * R * 0.15, py + R * 0.55, (1 - k / 11) * 0.7, add=True)
        paste(frame, self.glow, x, y, 0.85 + 0.15 * math.sin(t * 2.2), add=True)
        rad = math.radians(tilt)
        tail = self.tails[int(t * 12 / 1.6) % 12]
        tx, ty = x + math.sin(rad) * R * 2.0, y + math.cos(rad) * R * 1.95
        paste(frame, tail, tx, ty, 1.0, add=True)
        wow = 0.42 * dur < t < 0.58 * dur
        b = (t + ph * 3) % 3.6
        state = "closed" if 0.05 < b < 0.12 else "half" if b < 0.17 else ("wow" if wow else "open")
        img = self.states[state]
        breathe = 1 + 0.03 * math.sin(t * 2.1)
        if abs(breathe - 1) > 0.004:
            img = img.resize((int(img.width * breathe), int(img.height * breathe)), Image.BILINEAR)
        img = img.rotate(tilt, resample=Image.BICUBIC, center=(self.anchor[0] * breathe, self.anchor[1] * breathe))
        sp = from_pil(img)
        ax, ay = self.anchor[0] * breathe, self.anchor[1] * breathe
        paste(frame, sp, x + (img.width / 2 - ax), y + (img.height / 2 - ay))
        # anten ucu parıltısı
        txp, typ = self.tip
        c, s_ = math.cos(-rad), math.sin(-rad)
        sx = x + (txp * c - typ * s_) * R * breathe
        sy = y + (txp * s_ + typ * c) * R * breathe
        paste(frame, self.star_glow, sx, sy, 0.6 + 0.4 * math.sin(t * 3.3), add=True)
        # şaşırma anında kıvılcım patlaması
        tw = t - 0.42 * dur
        if 0 < tw < 1.4:
            for i in range(10):
                ang = i * 0.628 + 0.3
                dist = R * (1.2 + tw * 2.4)
                paste(frame, self.spark, x + math.cos(ang) * dist, y + math.sin(ang) * dist, (1 - tw / 1.4) * 0.9, add=True)


# ---------------------------------------------------------------- sahneler
def scene_galaxy(w, rng, nrng, pal):
    size = int(W * 1.25)
    arms = rng.choice([2, 3])
    n = 14000
    d = nrng.random(n) ** 0.65
    arm = nrng.integers(0, arms, n)
    ang = arm * 2 * np.pi / arms + d * rng.uniform(3.8, 5.2) + nrng.normal(0, 0.32, n) * (1 - d * 0.4)
    xs = (size / 2 + np.cos(ang) * d * size * 0.47).astype(int).clip(0, size - 1)
    ys = (size / 2 + np.sin(ang) * d * size * 0.47).astype(int).clip(0, size - 1)
    c1, c2 = rgb(pal["neb"][0]), rgb(pal["neb"][1])
    mix = (nrng.random(n) < 0.5)[:, None]
    col = np.where(mix, c1, c2) * d[:, None] + np.array([1, .92, .8]) * (1 - d[:, None])
    col *= (0.4 + nrng.random(n) * 0.9)[:, None]
    arr = np.zeros((size, size, 3), np.float32)
    np.add.at(arr, (ys, xs), col)
    img = Image.fromarray((np.clip(arr * 0.9, 0, 1) * 255).astype(np.uint8))
    img = blur_add(img, (0, 2, 10, 40), (0.9, 1.0, 0.9, 0.8))
    core = glow(size * 0.16, [1, .9, .75], 2.0, 0.9).rgb
    base = np.asarray(img, np.float32) / 255
    o = (size - core.shape[0]) // 2
    base[o:o + core.shape[0], o:o + core.shape[0]] += core
    disk = Image.fromarray((np.clip(base, 0, 1) * 255).astype(np.uint8))
    cy, tilt, spin = rng.uniform(0.24, 0.32), rng.uniform(-18, 18), rng.choice([-1, 1]) * rng.uniform(4, 7)
    squash = rng.uniform(0.42, 0.55)

    def draw(frame, t, dur):
        im = disk.rotate(spin * t, resample=Image.BILINEAR).resize((size, int(size * squash)), Image.BILINEAR)
        im = im.rotate(tilt, resample=Image.BILINEAR, expand=True)
        paste(frame, from_pil_add(im), W * 0.5, H * cy, 0.95, add=True)
    return draw, None


def scene_islands(w, rng, nrng, pal):
    isl = []
    for i in range(5):
        depth = rng.uniform(0.45, 1.25)
        iw = int(W * rng.uniform(0.18, 0.34) * depth)
        ih = int(iw * rng.uniform(0.55, 0.8))
        S = 2
        img = Image.new("RGBA", (iw * S, int(ih * 2.6) * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        top = ih * 0.18 * S
        pts = [(0, top)]
        for k in range(1, 8):
            pts.append((iw * S * k / 8, top - math.sin(k / 8 * math.pi) * ih * 0.12 * S + rng.uniform(-2, 2)))
        pts.append((iw * S, top))
        pts += [(iw * S * 0.85, ih * 0.55 * S), (iw * S * 0.62, ih * 0.78 * S), (iw * S * 0.47, ih * S),
                (iw * S * 0.3, ih * 0.7 * S), (iw * S * 0.12, ih * 0.45 * S)]
        rock = tuple(int(v * 255) for v in rgb(pal["bottom"]) * 0.55) + (255,)
        d.polygon(pts, fill=rock)
        grass = tuple(int(v * 255) for v in rgb(pal["neb"][2]) * 0.9) + (255,)
        d.line(pts[:9], fill=grass, width=int(ih * 0.05 * S) + 2)
        for _ in range(rng.randint(2, 5)):
            tx = rng.uniform(0.15, 0.85) * iw * S
            th = rng.uniform(0.15, 0.3) * ih * S
            d.polygon([(tx - th * 0.25, top - th * 0.05), (tx + th * 0.25, top - th * 0.05), (tx, top - th)], fill=grass)
        img = img.resize((iw, int(ih * 2.6)), Image.LANCZOS)
        fall = Image.new("RGB", img.size)
        fd = ImageDraw.Draw(fall)
        fx = int(iw * rng.uniform(0.3, 0.75))
        c = rgb(pal["neb"][rng.randrange(3)])
        for yy in range(int(ih * 0.2), img.size[1]):
            f = 1 - (yy - ih * 0.2) / (img.size[1] - ih * 0.2)
            fd.line([(fx - 1, yy), (fx + 1, yy)], fill=tuple(int(v * 255 * f) for v in c))
        fall = blur_add(fall, (0, 2, 8), (0.8, 0.7, 0.8))
        isl.append({"rock": from_pil(img), "fall": from_pil_add(fall), "x": rng.random(), "y": rng.uniform(0.1, 0.78),
                    "d": depth, "ph": rng.uniform(0, 6.28), "w": iw})
    isl.sort(key=lambda o: o["d"])
    direction = rng.choice([-1, 1])

    def draw(frame, t, dur):
        for o in isl:
            span = W + o["w"] * 2
            x = (o["x"] * span + direction * t * 9 * o["d"]) % span - o["w"]
            y = o["y"] * H + math.sin(t * 0.6 + o["ph"]) * 8 * o["d"]
            paste(frame, o["fall"], x, y, 0.8, add=True)
            paste(frame, o["rock"], x, y, min(1.0, 0.55 + o["d"] * 0.4))
    return draw, None


def scene_ring(w, rng, nrng, pal):
    Rp = int(W * rng.uniform(0.19, 0.26))
    base = rgb(pal["neb"][rng.randrange(3)]) * 0.9 + 0.1
    planet = from_pil(sphere(Rp, base, rng))
    n = int(Rp * 4.6)
    y, x = (np.mgrid[:n, :n] - n / 2).astype(np.float32)
    tilt = rng.uniform(-0.45, 0.45)
    u = x * math.cos(tilt) + y * math.sin(tilt)
    v = (-x * math.sin(tilt) + y * math.cos(tilt)) / 0.26
    rr = np.sqrt(u * u + v * v) / Rp
    bandn = 0.55 + 0.45 * np.sin(rr * rng.uniform(28, 40)) ** 2
    ra = np.clip((rr - 1.35) * 8, 0, 1) * np.clip((2.15 - rr) * 8, 0, 1) * bandn * 0.85
    rcol = (rgb(pal["neb"][(pal["neb"].index(pal["neb"][0]) + 1) % 3]) * 0.6 + 0.4)
    ring = np.concatenate([np.broadcast_to(rcol, ra.shape + (3,)), ra[..., None]], -1)
    back = ring.copy(); back[..., 3] *= (v < 0)
    front = ring.copy(); front[..., 3] *= (v >= 0)
    canvas = Image.fromarray((back * 255).astype(np.uint8), "RGBA")
    pim = sphere(Rp, base, rng)
    canvas.alpha_composite(pim, ((n - pim.width) // 2, (n - pim.height) // 2))
    canvas.alpha_composite(Image.fromarray((front * 255).astype(np.uint8), "RGBA"))
    sp = from_pil(canvas)
    atm = glow(Rp * 1.35, base, 2.5, 0.35)
    px = W * rng.uniform(0.3, 0.7)
    del planet

    def draw(frame, t, dur):
        e = t / dur
        e = e * e * (3 - 2 * e)
        py = H * (1.05 - 0.72 * e)
        paste(frame, atm, px, py, 1, add=True)
        paste(frame, sp, px, py)
    return draw, None


def scene_crystal(w, rng, nrng, pal):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glowl = Image.new("RGB", (W, H))
    gd = ImageDraw.Draw(glowl)
    items = []
    for _ in range(14):
        items.append((rng.uniform(-0.05, 1.05) * W, rng.uniform(0.14, 0.42) * H, rng.uniform(0.045, 0.1) * W, rng.randrange(3)))
    items.sort(key=lambda o: -o[1])
    for cx, ch, cw, ci in items:
        c = rgb(pal["neb"][ci])
        mask = Image.new("L", (W, H))
        md = ImageDraw.Draw(mask)
        tilt = rng.uniform(-0.28, 0.28)
        def rot(px, py, bx=cx, by=H + 5, tl=tilt):
            return (bx + (px - bx) * math.cos(tl) - (py - by) * math.sin(tl), by + (px - bx) * math.sin(tl) + (py - by) * math.cos(tl))
        poly = [rot(*q) for q in [(cx, H - ch), (cx + cw / 2, H - ch * 0.8), (cx + cw * 0.42, H + 5), (cx - cw * 0.42, H + 5), (cx - cw / 2, H - ch * 0.8)]]
        md.polygon(poly, fill=255)
        g = np.linspace(0, 1, H, dtype=np.float32)[:, None]
        rel = np.clip((g * H - (H - ch)) / ch, 0, 1)
        colarr = np.clip(c * (0.3 + 0.7 * (1 - rel))[..., None] + (0.22 * (1 - rel) ** 3)[..., None], 0, 1) * 255
        colimg = Image.fromarray(np.broadcast_to(colarr, (H, W, 3)).astype(np.uint8))
        rgba = colimg.convert("RGBA")
        afade = Image.fromarray((np.broadcast_to(0.95 - rel * 0.45, (H, W)) * 255).astype(np.uint8))
        rgba.putalpha(Image.fromarray((np.asarray(mask, np.float32) * np.asarray(afade, np.float32) / 255).astype(np.uint8)))
        layer.alpha_composite(rgba)
        hl = [poly[0], rot(cx + cw * 0.1, H - ch * 0.8), rot(cx + cw * 0.04, H)]
        ImageDraw.Draw(layer).line(hl, fill=(255, 255, 255, 110), width=2)
        gd.polygon(poly, fill=tuple(int(v * 140) for v in c))
    sp = from_pil(layer)
    gl = from_pil_add(glowl.filter(ImageFilter.GaussianBlur(26)), 1.0)
    shards = [(rng.random() * W, rng.random(), rng.uniform(0.6, 1.6), rng.uniform(0, 6.28)) for _ in range(28)]
    dot = glow(7, rgb(pal["neb"][2]) * 0.5 + 0.5, 1.6, 0.9)

    def draw(frame, t, dur):
        paste(frame, gl, W / 2, H / 2, 0.7 + 0.3 * math.sin(t * 1.4), add=True)
        paste(frame, sp, W / 2, H / 2)
        for x, y0, sp_, ph in shards:
            yy = ((y0 - t * 0.012 * sp_) % 1.0) * H
            paste(frame, dot, x + math.sin(t + ph) * 12, yy, 0.5 + 0.5 * math.sin(t * 2 + ph), add=True)
    return draw, None


def scene_aurora(w, rng, nrng, pal):
    SW, SH = W * 2, int(H * 0.62)
    xs = np.arange(SW, dtype=np.float32) / SW * 2 * np.pi
    Y = np.arange(SH, dtype=np.float32)[:, None]
    strips = []
    for li in range(2):
        acc = np.zeros((SH, SW, 3), np.float32)
        for ci in range(2):
            c = rgb(pal["neb"][(li + ci) % 3])
            base = SH * rng.uniform(0.45, 0.75)
            curve = base + SH * 0.08 * np.sin(xs * rng.choice([1, 2]) + rng.uniform(0, 6)) + SH * 0.03 * np.sin(xs * rng.choice([3, 5]) + rng.uniform(0, 6))
            streak = 0.5 + 0.5 * np.asarray(Image.fromarray((nrng.random((1, SW // 6)) * 255).astype(np.uint8)).resize((SW, 1), Image.BICUBIC), np.float32)[0] / 255
            dist = curve[None, :] - Y
            val = np.where(dist >= 0, np.exp(-dist / (SH * 0.22)), np.exp(dist / (SH * 0.025)))
            acc += (val * streak[None, :])[..., None] * c * 0.55
        strips.append(acc)
    hills = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hills)
    pts = [(0, H)]
    for k in range(13):
        pts.append((W * k / 12, H * (0.8 + 0.06 * math.sin(k * 1.3 + rng.uniform(0, 1))) + rng.uniform(-20, 20)))
    pts.append((W, H))
    hd.polygon(pts, fill=tuple(int(v * 255) for v in rgb(pal["top"]) * 0.6) + (255,))
    lights = Image.new("RGB", (W, H))
    ld = ImageDraw.Draw(lights)
    for _ in range(18):
        lx, ly = rng.uniform(0, W), rng.uniform(H * 0.87, H * 0.98)
        ld.ellipse([lx - 2, ly - 2, lx + 2, ly + 2], fill=(255, 210, 140))
    hs, ls = from_pil(hills), from_pil_add(blur_add(lights, (0, 3, 10), (1, 0.8, 0.5)))
    speeds = [rng.uniform(10, 18), -rng.uniform(6, 12)]

    def draw(frame, t, dur):
        for strip, sp_ in zip(strips, speeds):
            off = int(t * sp_) % SW
            band = np.roll(strip, -off, axis=1)[:, :W]
            frame[:SH] += band * (0.8 + 0.2 * math.sin(t * 0.7 + sp_))
        paste(frame, hs, W / 2, H / 2)
        paste(frame, ls, W / 2, H / 2, 0.8, add=True)
    return draw, None


def scene_blackhole(w, rng, nrng, pal):
    R = int(W * rng.uniform(0.11, 0.14))
    n = int(R * 6.2)
    y, x = (np.mgrid[:n, :n] - n / 2).astype(np.float32)
    rr = np.sqrt(x * x + y * y) / R
    ang = np.arctan2(y, x)
    prof = np.clip((rr - 1.25) * 3, 0, 1) * np.exp(-np.clip(rr - 1.5, 0, None) * 1.25) * (rr < 3)
    tex = 0.45 + 0.55 * np.asarray(Image.fromarray((nrng.random((24, 160)) * 255).astype(np.uint8)).resize((n, n), Image.BICUBIC), np.float32) / 255
    streaks = 0.6 + 0.4 * np.sin(ang * 9 + rr * 7) ** 2
    hot = np.array([1, .86, .62], np.float32)
    c = rgb(pal["neb"][0])
    colr = (hot * np.clip(2.2 - rr, 0, 1)[..., None] + c * np.clip(rr - 1.2, 0, 1)[..., None])
    disk = (prof * tex * streaks)[..., None] * colr * 1.3
    disk_img = Image.fromarray((np.clip(disk, 0, 1) * 255).astype(np.uint8))
    squash = 0.24
    dh = int(n * squash)
    upper = np.zeros((dh, n, 1), np.float32); upper[: dh // 2] = 1
    lower = 1 - upper
    hole = Image.new("RGBA", (int(R * 2.4), int(R * 2.4)), (0, 0, 0, 0))
    ImageDraw.Draw(hole).ellipse([R * 0.2, R * 0.2, R * 2.2, R * 2.2], fill=(0, 0, 0, 255))
    hole_sp = from_pil(hole.filter(ImageFilter.GaussianBlur(1.2)))
    ring = Image.new("RGB", (int(R * 3), int(R * 3)))
    ImageDraw.Draw(ring).ellipse([R * 0.47, R * 0.47, R * 2.53, R * 2.53], outline=(255, 214, 160), width=3)
    ring_sp = from_pil_add(blur_add(ring, (0, 3, 14), (0.9, 0.8, 0.9)))
    lens = Image.new("RGB", (int(R * 3.6), int(R * 3.6)))
    ImageDraw.Draw(lens).arc([R * 0.3, R * 0.75, R * 3.3, R * 2.85], 180, 360, fill=tuple(int(v * 255) for v in hot), width=int(R * 0.12))
    lens_sp = from_pil_add(blur_add(lens, (2, 8, 22), (0.6, 0.6, 0.7)))
    halo = glow(R * 4, c * 0.7 + 0.3, 2.6, 0.35)
    cx, cy = W * 0.5, H * rng.uniform(0.25, 0.3)
    spin = rng.choice([-1, 1]) * 22

    def draw(frame, t, dur):
        paste(frame, halo, cx, cy, 1, add=True)
        im = disk_img.rotate(spin * t, resample=Image.BILINEAR).resize((n, dh), Image.BILINEAR)
        arr = np.asarray(im, np.float32) / 255
        paste(frame, Sprite(arr * upper), cx, cy, 1, add=True)
        paste(frame, lens_sp, cx, cy - R * 0.25, 0.9, add=True)
        paste(frame, hole_sp, cx, cy)
        paste(frame, ring_sp, cx, cy, 0.8 + 0.2 * math.sin(t * 2), add=True)
        paste(frame, Sprite(arr * lower), cx, cy, 1.15, add=True)
    return draw, None


def scene_jelly(w, rng, nrng, pal):
    kinds = []
    for ci in range(3):
        c = rgb(pal["neb"][ci]) * 0.7 + 0.3
        frames = []
        for p in range(8):
            s = 60
            img = Image.new("RGB", (s * 3, s * 5))
            d = ImageDraw.Draw(img)
            cx, top = s * 1.5, s * 0.6
            d.pieslice([cx - s, top, cx + s, top + s * 1.6], 180, 360, fill=tuple(int(v * 120) for v in c))
            d.arc([cx - s, top, cx + s, top + s * 1.6], 180, 360, fill=tuple(int(v * 255) for v in c), width=4)
            for k in range(5):
                bx = cx - s * 0.75 + k * s * 0.375
                pts = [(bx + math.sin(p / 8 * 6.283 + j * 0.45 + k) * s * 0.15 * j / 10, top + s * 0.8 + j * s * 0.32) for j in range(11)]
                d.line(pts, fill=tuple(int(v * 200) for v in c), width=3)
            frames.append(from_pil_add(blur_add(img, (0, 3, 12), (0.8, 0.7, 0.6))))
        kinds.append(frames)
    jel = [{"x": rng.uniform(0.06, 0.94), "y": rng.random(), "sc": rng.uniform(0.45, 1.1), "sp": rng.uniform(0.5, 1.0),
            "ph": rng.uniform(0, 6.28), "k": rng.randrange(3)} for _ in range(9)]
    cache = {}
    plank = [(rng.random() * W, rng.random(), rng.uniform(0, 6.28)) for _ in range(50)]
    dot = glow(4, rgb(pal["neb"][1]) * 0.5 + 0.5, 1.5, 0.8)

    def sized(k, p, sc):
        key = (k, p, round(sc, 2))
        if key not in cache:
            sp = kinds[k][p]
            h, w_ = sp.rgb.shape[:2]
            im = Image.fromarray((np.clip(sp.rgb, 0, 1) * 255).astype(np.uint8)).resize((int(w_ * sc), int(h * sc)), Image.BILINEAR)
            cache[key] = from_pil_add(im)
        return cache[key]

    def draw(frame, t, dur):
        for x, y0, ph in plank:
            paste(frame, dot, x + math.sin(t * 0.5 + ph) * 15, ((y0 - t * 0.008) % 1) * H, 0.5 + 0.5 * math.sin(t * 2 + ph), add=True)
        for j in jel:
            yy = ((j["y"] - t * 0.011 * j["sp"]) % 1.25 - 0.12) * H
            xx = j["x"] * W + math.sin(t * 0.7 + j["ph"]) * 18
            p = int((t * 1.6 + j["ph"]) * 8 / 6.283 * 2) % 8
            paste(frame, sized(j["k"], p, j["sc"]), xx, yy, 0.9, add=True)
    return draw, None


def scene_nebula(w, rng, nrng, pal):
    stars = []
    for _ in range(rng.randint(2, 3)):
        img = Image.new("RGB", (240, 240))
        d = ImageDraw.Draw(img)
        d.line([(120, 10), (120, 230)], fill=(255, 255, 255), width=2)
        d.line([(10, 120), (230, 120)], fill=(255, 255, 255), width=2)
        d.ellipse([112, 112, 128, 128], fill=(255, 255, 255))
        sp = from_pil_add(blur_add(img, (1, 4, 20), (0.8, 0.8, 1.0)))
        sp.rgb *= rgb(rng.choice(pal["neb"])) * 0.5 + 0.5
        stars.append((sp, rng.uniform(0.15, 0.85) * W, rng.uniform(0.12, 0.7) * H, rng.uniform(0, 6.28), rng.uniform(0.5, 1.0)))
    cloud = Image.new("RGB", (W // 4, H // 4))
    cd = ImageDraw.Draw(cloud)
    for _ in range(6):
        c = rgb(rng.choice(pal["neb"]))
        r_ = rng.uniform(0.2, 0.45) * W / 4
        x, y = rng.uniform(0, W / 4), rng.uniform(0, H / 4)
        cd.ellipse([x - r_, y - r_, x + r_, y + r_], fill=tuple(int(v * 150) for v in c))
    cloud = cloud.filter(ImageFilter.GaussianBlur(14)).resize((W, H), Image.BICUBIC)
    cl = np.asarray(cloud, np.float32) / 255 * (0.3 + lowres_noise(nrng, H, W)[..., None])
    csp = Sprite(cl)

    def draw(frame, t, dur):
        paste(frame, csp, W / 2 + math.sin(t * 0.2) * 20, H / 2, 0.6 + 0.4 * math.sin(t * 0.5), add=True)
        for sp, x, y, ph, sc in stars:
            paste(frame, sp, x, y, sc * (0.75 + 0.25 * math.sin(t * 1.8 + ph)), add=True)
    return draw, None


SCENE_FUNCS = {"galaxy": scene_galaxy, "islands": scene_islands, "ring": scene_ring, "crystal": scene_crystal,
               "aurora": scene_aurora, "blackhole": scene_blackhole, "jelly": scene_jelly, "nebula": scene_nebula}


# ---------------------------------------------------------------- olaylar
def whale_sprite(pal, rng) -> Sprite:
    L = int(W * 0.62)
    S = 2
    img = Image.new("RGB", (L * S, int(L * 0.5) * S))
    d = ImageDraw.Draw(img)
    c = rgb(pal["neb"][rng.randrange(3)]) * 0.6 + 0.4
    fill = tuple(int(v * 60) for v in c)
    line = tuple(int(v * 230) for v in c)
    cy = L * 0.25 * S
    d.ellipse([L * 0.08 * S, cy - L * 0.11 * S, L * 0.78 * S, cy + L * 0.12 * S], fill=fill, outline=line, width=3 * S)
    d.polygon([(L * 0.1 * S, cy), (0, cy - L * 0.12 * S), (L * 0.03 * S, cy), (0, cy + L * 0.1 * S)], fill=fill, outline=line)
    d.polygon([(L * 0.45 * S, cy + L * 0.08 * S), (L * 0.36 * S, cy + L * 0.22 * S), (L * 0.52 * S, cy + L * 0.1 * S)], fill=fill, outline=line)
    for k in range(14):
        px = L * (0.2 + k * 0.04) * S
        d.ellipse([px - 3 * S, cy - L * 0.05 * S - 3 * S, px + 3 * S, cy - L * 0.05 * S + 3 * S], fill=line)
    d.ellipse([L * 0.68 * S - 5 * S, cy - 6 * S, L * 0.68 * S + 5 * S, cy + 4 * S], fill=(255, 255, 255))
    img = img.resize((L, int(L * 0.5)), Image.LANCZOS)
    return from_pil_add(blur_add(img, (0, 3, 12), (0.8, 0.6, 0.6)))


def meteor_sprite(angle_deg: float) -> Sprite:
    img = Image.new("RGB", (260, 260))
    d = ImageDraw.Draw(img)
    for k in range(120):
        f = k / 120
        v = int(255 * (1 - f) ** 1.5)
        d.line([(130 + k, 130), (131 + k, 130)], fill=(v, v, int(v * 0.9)), width=max(1, int(3 * (1 - f))))
    img = blur_add(img, (0, 2, 6), (1.0, 0.7, 0.5)).rotate(angle_deg, resample=Image.BILINEAR)
    return from_pil_add(img)


# ---------------------------------------------------------------- ana çizim
def render_video(w: dict, music_wav: str, out_mp4: str, preview_png: str | None = None) -> str:
    rng = random.Random(w["seed"])
    nrng = np.random.default_rng(w["seed"] % (2**32))
    pal, dur, lang = w["palette"], float(w["duration"]), w["lang"]
    bg = build_background(w, rng, nrng, 1.15 if w["scene"] == "nebula" else 0.6)
    BH, BW = bg.shape[:2]
    travel_x, travel_y = rng.uniform(-1, 1) * (BW - W) * 0.4, (BH - H) * rng.uniform(0.3, 0.45)
    vig = vignette()
    scene_draw, _ = SCENE_FUNCS[w["scene"]](w, rng, nrng, pal)
    lumo = Lumo(64, rgb(pal["neb"][0]) * 0.6 + 0.4)
    ph = rng.uniform(0, 6.28)

    tw = [(nrng.random() * W, nrng.random() * H, rng.uniform(0.5, 2.5), rng.uniform(0, 6.28), rng.uniform(0.2, 1.0))
          for _ in range(70)]
    tsp = glow(6, [1, 1, 1], 1.8, 1.0)
    planet = None
    if w["planet"]:
        pr = int(W * rng.uniform(0.045, 0.085))
        planet = (from_pil(sphere(pr, rgb(rng.choice(pal["neb"])) * 0.8 + 0.2, rng)),
                  rng.choice([rng.uniform(0.15, 0.3), rng.uniform(0.7, 0.85)]) * W, rng.uniform(0.08, 0.3) * H)
    whale = whale_sprite(pal, rng) if w["whale"] else None
    wdir = rng.choice([-1, 1])
    meteors = []
    for _ in range(rng.randint(3, 6)):
        ang = rng.uniform(20, 50)
        meteors.append((rng.uniform(0.08, 0.85) * dur, rng.uniform(0.15, 0.9) * W, rng.uniform(0.03, 0.35) * H, ang, meteor_sprite(ang + 180)))

    T = TEXT[lang]
    hook = text_layer([w.get("hook_text") or HOOKS[lang][w["hook"]]], [50], [(255, 255, 255, 255)], H * 0.15)
    card = text_layer([f"{T['world']} #{w['number']}", w["place"]], [26, 46], [(255, 205, 120, 255), (255, 255, 255, 255)], H * 0.775)
    end = text_layer([T["next"], T["follow"]], [44, 30], [(255, 255, 255, 255), (255, 205, 120, 255)], H * 0.16)

    nframes = int(dur * FPS)
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", music_wav, "-vf", "scale=1080:1920:flags=lanczos", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-pix_fmt", "yuv420p", "-profile:v", "high", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-flags", "+cgop",
           "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart", out_mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for fi in range(nframes):
            t = fi / FPS
            p = t / dur
            ox = int((BW - W) / 2 + travel_x * (p - 0.5))
            oy = int((BH - H) - (BH - H) * 0.15 - travel_y * p)
            frame = bg[oy:oy + H, ox:ox + W].copy()
            for x, y, sp_, tph, dpt in tw:
                yy = (y + t * 6 * dpt) % H
                paste(frame, tsp, x, yy, (0.25 + 0.75 * math.sin(t * sp_ + tph) ** 2) * dpt, add=True)
            if planet:
                paste(frame, planet[0], planet[1] - t * 2, planet[2] + t * 1.5)
            scene_draw(frame, t, dur)
            if whale is not None:
                wp = (t - dur * 0.28) / (dur * 0.5)
                if 0 <= wp <= 1:
                    x = (-0.45 + 1.9 * wp) * W if wdir > 0 else (1.45 - 1.9 * wp) * W
                    sp = whale if wdir > 0 else Sprite(whale.rgb[:, ::-1])
                    paste(frame, sp, x, H * 0.2 + math.sin(t * 1.2) * 14, 0.85 * min(1, wp * 6, (1 - wp) * 6), add=True)
            for t0, mx, my, ang, msp in meteors:
                mp = (t - t0) / 0.9
                if 0 <= mp <= 1:
                    dist = mp * W * 0.5
                    paste(frame, msp, mx + math.cos(math.radians(ang)) * dist, my + math.sin(math.radians(ang)) * dist,
                          math.sin(mp * math.pi), add=True)
            lumo.draw(frame, t, dur, ph)
            frame *= vig
            a = window(t, 0.15, 3.8)
            if a:
                paste(frame, hook, W / 2, H / 2, a)
            a = window(t, 4.2, 9.5)
            if a:
                paste(frame, card, W / 2, H / 2, a)
            a = window(t, dur - 3.4, dur + 1)
            if a:
                paste(frame, end, W / 2, H / 2, a)
            out = (np.clip(frame, 0, 1) * 255).astype(np.uint8)
            proc.stdin.write(out.tobytes())
            if preview_png and fi == int(nframes * 0.5):
                Image.fromarray(out).save(preview_png)
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("ffmpeg hata verdi")
    finally:
        if proc.poll() is None:
            proc.kill()
    return out_mp4
