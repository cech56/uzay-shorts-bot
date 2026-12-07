"""Eğlenceli fon müziği: her video için sıfırdan, özgün, hareketli bir parça üretir (telif riski yok).

Tarzlar: chiptune (8-bit oyun), pop (dans), funk, latin (reggaeton ritmi), cartoon (ukulele + zil),
synthwave (80'ler), disco, ska. Her parçanın tonu, temposu, akorları ve melodisi tohumdan gelir.
"""
from __future__ import annotations

import math
import os
import random
import subprocess
import wave

import numpy as np

SR = 44100
STYLES = ["chiptune", "pop", "funk", "latin", "cartoon", "synthwave", "disco", "ska"]
MAJOR = [0, 2, 4, 5, 7, 9, 11]
PROGS = [[0, 4, 5, 3], [0, 3, 4, 3], [5, 3, 0, 4], [0, 5, 3, 4], [3, 4, 0, 0], [0, 3, 0, 4], [0, 4, 3, 4]]


def hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def osc(kind: str, f: float, n: int, bright: float = 1.0) -> np.ndarray:
    t = np.arange(n) / SR
    if kind == "sine":
        return np.sin(2 * np.pi * f * t)
    K = max(1, min(int(28 * bright), int(9000 / max(f, 1))))
    out = np.zeros(n)
    for k in range(1, K + 1):
        if kind == "square" and k % 2 == 1:
            out += np.sin(2 * np.pi * k * f * t) / k
        elif kind == "tri" and k % 2 == 1:
            out += (-1) ** ((k - 1) // 2) * np.sin(2 * np.pi * k * f * t) / (k * k)
        elif kind == "saw":
            out += (-1) ** (k + 1) * np.sin(2 * np.pi * k * f * t) / k
        elif kind == "pulse":
            out += math.sin(k * math.pi * 0.25) * np.cos(2 * np.pi * k * f * t) / k
    norm = {"square": 1.1, "tri": 0.85, "saw": 1.2, "pulse": 0.9}[kind]
    return out / norm


def env(n: int, a: float = 0.004, decay: float = 4.0, sustain: float = 0.0, rel: float = 0.03) -> np.ndarray:
    t = np.arange(n) / SR
    e = sustain + (1 - sustain) * np.exp(-t * decay)
    ai = max(1, int(a * SR))
    e[:ai] *= np.linspace(0, 1, ai)
    ri = min(n, max(1, int(rel * SR)))
    e[n - ri:] *= np.linspace(1, 0, ri)
    return e


class Mix:
    def __init__(self, seconds: float):
        self.n = int(seconds * SR)
        self.L = np.zeros(self.n)
        self.R = np.zeros(self.n)

    def put(self, sig: np.ndarray, at: float, gain: float = 1.0, pan: float = 0.5) -> None:
        s = int(at * SR)
        if s >= self.n or s < 0:
            return
        e = min(self.n, s + len(sig))
        self.L[s:e] += sig[: e - s] * gain * (1 - pan) * 2 ** 0.5 * 0.71
        self.R[s:e] += sig[: e - s] * gain * pan * 2 ** 0.5 * 0.71


# ------------------------------------------------------------- davullar
def kick(nr):
    n = int(0.32 * SR); t = np.arange(n) / SR
    f = 48 + 110 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9) * 1.1


def snare(nr, tone=190):
    n = int(0.22 * SR); t = np.arange(n) / SR
    noise = np.diff(nr.standard_normal(n + 1))
    noise = np.convolve(noise, np.ones(3) / 3, 'same')
    return noise * np.exp(-t * 22) * 0.35 + np.sin(2 * np.pi * tone * t) * np.exp(-t * 30) * 0.6


def clap(nr):
    n = int(0.25 * SR); t = np.arange(n) / SR
    noise = np.diff(nr.standard_normal(n + 1))
    e = np.zeros(n)
    for d in (0.0, 0.011, 0.022):
        e += np.where(t >= d, np.exp(-(t - d) * 90), 0)
    e += np.where(t >= 0.03, np.exp(-(t - 0.03) * 16) * 0.6, 0)
    noise = np.convolve(noise, np.ones(3) / 3, 'same')
    return noise * e * 0.45


def hat(nr, open_=False):
    n = int((0.25 if open_ else 0.06) * SR); t = np.arange(n) / SR
    noise = np.diff(np.diff(nr.standard_normal(n + 2)))
    noise = np.convolve(noise, [0.5, 0.5], 'same')
    return noise * np.exp(-t * (14 if open_ else 70)) * 0.045


def chip_noise(nr, long_=False):
    n = int((0.12 if long_ else 0.04) * SR); t = np.arange(n) / SR
    steps = np.repeat(nr.choice([-1.0, 1.0], n // 20 + 1), 20)[:n]
    return steps * np.exp(-t * (25 if long_ else 80)) * 0.25


# ------------------------------------------------------------- enstrümanlar
def inst(name: str, midi: float, dur: float) -> np.ndarray:
    f = hz(midi)
    n = int(max(dur, 0.05) * SR)
    t = np.arange(n) / SR
    if name == "chip_lead":
        vib = 1 + 0.004 * np.sin(2 * np.pi * 6 * t) * np.clip(t / 0.15, 0, 1)
        return osc("square", f, n, 0.6) * env(n, 0.002, 2.0, 0.55, 0.02) * 0.5 * vib
    if name == "chip_bass":
        return osc("tri", f, n) * env(n, 0.002, 3, 0.6, 0.02)
    if name == "chip_arp":
        return osc("pulse", f, n, 0.5) * env(n, 0.002, 14) * 0.35
    if name == "saw_lead":
        return (osc("saw", f, n, 0.5) + osc("saw", f * 1.006, n, 0.5)) * env(n, 0.005, 3.5, 0.35, 0.05) * 0.3
    if name == "pluck":
        return osc("saw", f, n, 0.35) * env(n, 0.002, 9) * 0.45
    if name == "stab":
        return osc("saw", f, n, 0.4) * env(n, 0.003, 12, 0, 0.02) * 0.35
    if name == "bass":
        return osc("saw", f, n, 0.18) * env(n, 0.003, 5, 0.4, 0.02) * 0.9
    if name == "funk_bass":
        return osc("square", f, n, 0.15) * env(n, 0.002, 7, 0.25, 0.015) * 1.0
    if name == "clav":
        return osc("pulse", f, n, 0.7) * env(n, 0.001, 22) * 0.45
    if name == "brass":
        sw = np.clip(t / 0.06, 0, 1)
        return osc("saw", f, n, 0.25 + 0.4 * sw.mean()) * env(n, 0.03, 3, 0.5, 0.05) * 0.35
    if name == "marimba":
        return (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * f * 4 * t) * np.exp(-t * 30)) * env(n, 0.001, 8) * 0.7
    if name == "uke":
        return (osc("tri", f, n) * 0.7 + osc("saw", f, n, 0.2) * 0.3) * env(n, 0.001, 6) * 0.5
    if name == "glock":
        return (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * f * 2.76 * t) * np.exp(-t * 6)
                + 0.15 * np.sin(2 * np.pi * f * 5.4 * t) * np.exp(-t * 12)) * env(n, 0.001, 3.2) * 0.55
    if name == "pad":
        return (osc("saw", f, n, 0.15) + osc("saw", f * 1.008, n, 0.15)) * env(n, 0.25, 0.4, 0.7, 0.3) * 0.18
    if name == "bell_lead":
        return (osc("square", f, n, 0.35) * 0.6 + np.sin(2 * np.pi * f * 2 * t) * 0.4) * env(n, 0.003, 3, 0.3, 0.05) * 0.45
    if name == "organ":
        return (np.sin(2 * np.pi * f * t) + 0.5 * np.sin(2 * np.pi * f * 2 * t) + 0.25 * np.sin(2 * np.pi * f * 3 * t)) * env(n, 0.005, 10, 0, 0.02) * 0.35
    raise ValueError(name)


# Her tarzın davul kalıbı (16'lık adımlar), bas kalıbı ve sesleri
STYLE_DEF = {
    "chiptune": dict(bpm=(132, 150), kick=[0, 8, 10], snare=[4, 12], hat=[0, 2, 4, 6, 8, 10, 12, 14], drum="chip",
                     bass=[(0, 0), (2, 12), (4, 0), (6, 12), (8, 0), (10, 12), (12, 0), (14, 12)], bass_inst="chip_bass",
                     chords="arp", chord_inst="chip_arp", lead="chip_lead", lead_oct=12, swing=0.0),
    "pop": dict(bpm=(116, 128), kick=[0, 4, 8, 12], clap=[4, 12], ohat=[2, 6, 10, 14], drum="pop",
                bass=[(2, 0), (6, 0), (10, 0), (14, 12)], bass_inst="bass", chords="stab", chord_steps=[2, 6, 10, 14],
                chord_inst="stab", lead="saw_lead", lead_oct=12, swing=0.0, pump=True),
    "funk": dict(bpm=(98, 112), kick=[0, 3, 7, 10], snare=[4, 12], hat=list(range(16)), drum="pop",
                 bass=[(0, 0), (3, 12), (6, 0), (8, 0), (10, 12), (11, 10), (14, 7)], bass_inst="funk_bass",
                 chords="stab", chord_steps=[2, 5, 9, 13], chord_inst="clav", lead="brass", lead_oct=12, swing=0.08),
    "latin": dict(bpm=(90, 100), kick=[0, 4, 8, 12], snare=[3, 6, 11, 14], shaker=list(range(16)), drum="pop",
                  bass=[(0, 0), (3, 0), (8, 0), (11, 7)], bass_inst="bass", chords="stab", chord_steps=[0, 3, 6, 10, 12],
                  chord_inst="pluck", lead="marimba", lead_oct=12, swing=0.0),
    "cartoon": dict(bpm=(110, 124), kick=[0, 8], clap=[4, 12], shaker=[2, 6, 10, 14], drum="pop",
                    bass=[(0, 0), (8, 7)], bass_inst="bass", chords="strum", chord_steps=[4, 6, 12, 14],
                    chord_inst="uke", lead="glock", lead_oct=24, swing=0.12),
    "synthwave": dict(bpm=(100, 114), kick=[0, 8], snare=[4, 12], hat=[2, 6, 10, 14], drum="pop",
                      bass=[(i, 0) for i in range(0, 16, 2)], bass_inst="bass", chords="pad", chord_inst="pad",
                      lead="bell_lead", lead_oct=12, swing=0.0),
    "disco": dict(bpm=(114, 124), kick=[0, 4, 8, 12], clap=[4, 12], ohat=[2, 6, 10, 14], hat=list(range(0, 16, 2)), drum="pop",
                  bass=[(0, 0), (2, 12), (4, 0), (6, 12), (8, 0), (10, 12), (12, 0), (14, 12)], bass_inst="funk_bass",
                  chords="stab", chord_steps=[2, 6, 10, 14], chord_inst="clav", lead="saw_lead", lead_oct=12, swing=0.0, pump=True),
    "ska": dict(bpm=(140, 160), kick=[0, 8], snare=[4, 12], hat=list(range(0, 16, 2)), drum="pop",
                bass=[(0, 0), (4, 4), (8, 7), (12, 9)], bass_inst="funk_bass", chords="stab", chord_steps=[2, 6, 10, 14],
                chord_inst="organ", lead="brass", lead_oct=12, swing=0.0),
}

RHYTHMS = [  # 2 ölçülük (32 adım) melodi ritimleri: (adım, uzunluk)
    [(0, 2), (2, 2), (4, 4), (8, 2), (10, 2), (12, 4), (16, 2), (18, 2), (20, 2), (22, 2), (24, 8)],
    [(0, 3), (3, 3), (6, 2), (8, 4), (12, 4), (16, 3), (19, 3), (22, 2), (24, 6), (30, 2)],
    [(0, 2), (2, 1), (3, 3), (6, 2), (8, 2), (10, 2), (12, 4), (16, 2), (18, 1), (19, 3), (22, 2), (24, 4), (28, 4)],
    [(0, 4), (4, 2), (6, 2), (8, 4), (12, 2), (14, 2), (16, 4), (20, 4), (24, 2), (26, 2), (28, 4)],
    [(2, 2), (4, 2), (6, 2), (8, 3), (11, 3), (14, 2), (18, 2), (20, 2), (22, 2), (24, 4), (28, 2), (30, 2)],
]


def _motif(rng: random.Random, prog: list[int], bar0: int) -> list[tuple[int, int, int]]:
    """(adım, uzunluk, gam derecesi) listesi; akor seslerine yaslanan, akılda kalan bir melodi."""
    rhythm = rng.choice(RHYTHMS)
    deg = rng.choice([0, 2, 4, 7])
    out = []
    for st, ln in rhythm:
        chord = prog[(bar0 + st // 16) % len(prog)]
        tones = [chord, chord + 2, chord + 4, chord + 7]
        if st % 8 == 0:
            deg = min(tones, key=lambda d: abs(d - deg) + rng.random() * 2)
        else:
            deg += rng.choice([-2, -1, -1, 1, 1, 2, 0])
        deg = max(-2, min(11, deg))
        out.append((st, ln, deg))
    return out


def _deg_midi(root: int, d: int) -> int:
    return root + MAJOR[d % 7] + 12 * (d // 7)


def generate_fun(out_wav: str, seconds: float, seed: int | None = None, style: str | None = None) -> str:
    rng = random.Random(seed)
    nr = np.random.default_rng(rng.randint(0, 2**31))
    style = style or rng.choice(STYLES)
    S = STYLE_DEF[style]
    bpm = rng.uniform(*S["bpm"])
    step = 60 / bpm / 4
    bar = step * 16
    root = 48 + rng.randint(0, 11)  # bas oktavı
    prog = rng.choice(PROGS)
    nbars = int(math.ceil(seconds / bar)) + 1
    m = Mix(seconds + 1)

    kit = {"kick": kick(nr), "snare": snare(nr), "clap": clap(nr), "hat": hat(nr), "ohat": hat(nr, True),
           "shaker": hat(nr) * 0.6, "cn": chip_noise(nr), "cnl": chip_noise(nr, True)}
    if S["drum"] == "chip":
        kit["snare"], kit["hat"] = kit["cnl"], kit["cn"]

    def when(b, s):
        sw = S["swing"] * step if s % 2 == 1 else 0.0
        return b * bar + s * step + sw

    A = _motif(rng, prog, 0)
    B = _motif(rng, prog, 2)
    order = [A, A, B, A]

    for b in range(nbars):
        chord_deg = prog[b % len(prog)]
        croot = _deg_midi(root, chord_deg)
        triad = [_deg_midi(root + 12, chord_deg + k) for k in (0, 2, 4)]
        fill = (b % 4 == 3)
        # davullar
        for s in S.get("kick", []):
            m.put(kit["kick"], when(b, s), 0.95)
        for s in S.get("snare", []):
            m.put(kit["snare"], when(b, s), 0.7, 0.48)
        for s in S.get("clap", []):
            m.put(kit["clap"], when(b, s), 0.75, 0.52)
        for s in S.get("hat", []):
            m.put(kit["hat"], when(b, s), 0.9 if s % 4 == 2 else 0.55, 0.62)
        for s in S.get("ohat", []):
            m.put(kit["ohat"], when(b, s), 0.7, 0.38)
        for s in S.get("shaker", []):
            m.put(kit["shaker"], when(b, s), 0.8 if s % 2 else 0.45, 0.7)
        if fill:
            for s in (13, 14, 15):
                m.put(kit["snare"], when(b, s), 0.45 + 0.1 * (s - 13), 0.45)
        # bas
        for s, off in S["bass"]:
            m.put(inst(S["bass_inst"], croot - 12 + off, step * 1.7), when(b, s), 0.75)
        # akorlar
        mode = S["chords"]
        if mode == "arp":
            for s in range(16):
                m.put(inst(S["chord_inst"], triad[s % 3] + 12, step * 0.9), when(b, s), 0.5, 0.3 + 0.4 * (s % 2))
        elif mode == "stab":
            for s in S["chord_steps"]:
                for k, nt in enumerate(triad):
                    m.put(inst(S["chord_inst"], nt, step * 1.5), when(b, s), 0.45, 0.35 + 0.15 * k)
        elif mode == "strum":
            for s in S["chord_steps"]:
                for k, nt in enumerate(triad + [triad[0] + 12]):
                    m.put(inst(S["chord_inst"], nt, step * 3), when(b, s) + k * 0.012, 0.42, 0.3 + 0.13 * k)
        elif mode == "pad":
            for k, nt in enumerate(triad):
                m.put(inst("pad", nt, bar * 1.05), b * bar, 0.5, 0.3 + 0.2 * k)
        # melodi (ilk ölçüden itibaren: Short'ta hemen başlasın)
        motif = order[(b // 2) % 4]
        for st, ln, d in motif:
            if st // 16 != b % 2:
                continue
            midi = _deg_midi(root + S["lead_oct"], d)
            m.put(inst(S["lead"], midi, step * ln * 0.95), when(b, st % 16), 0.6, 0.5)
            if style in ("cartoon", "chiptune") and ln >= 4:  # tatlı süsleme
                m.put(inst(S["lead"], midi + 12, step), when(b, st % 16) + step * 2, 0.25, 0.6)

    L, R = m.L, m.R
    if S.get("pump"):
        t = (np.arange(len(L)) / SR) % (step * 4)
        p = 1 - 0.35 * np.exp(-t * 14)
        L, R = L * p, R * p
    peak = max(np.abs(L).max(), np.abs(R).max()) + 1e-9
    st_ = np.stack([L, R], 1) / peak
    st_ = np.tanh(st_ * 1.6) / np.tanh(1.6) * 0.8
    raw = out_wav + ".raw.wav"
    with wave.open(raw, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st_ * 32767).astype(np.int16).tobytes())
    echo = {"synthwave": "aecho=0.8:0.6:320|480:0.3|0.2,", "cartoon": "aecho=0.8:0.5:90:0.15,",
            "chiptune": "aecho=0.8:0.4:150:0.12,"}.get(style, "aecho=0.8:0.4:60:0.08,")
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", raw, "-af",
        f"{echo}afade=t=in:d=0.3,afade=t=out:st={max(seconds - 1.5, 0):.2f}:d=1.5,loudnorm=I=-15:TP=-1.5",
        "-ar", str(SR), "-t", f"{seconds:.2f}", out_wav,
    ], check=True)
    os.remove(raw)
    return out_wav
