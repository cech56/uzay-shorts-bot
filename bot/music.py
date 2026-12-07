"""Fon müziği.

1) music/ klasöründe parça varsa (ör. YouTube Ses Kitaplığı'ndan indirilenler) oradan rastgele seçer.
2) Yoksa her video için SIFIRDAN, özgün, sakin bir ambient müzik üretir (telif riski sıfır).
"""
from __future__ import annotations

import glob
import json
import os
import random
import subprocess
import wave

import numpy as np

SR = 44100
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".ogg", ".flac")

# Sakin akor yürüyüşleri (majör gamda derece, 0 = I)
PROGRESSIONS = [
    [0, 5, 3, 4], [0, 3, 5, 4], [5, 3, 0, 4], [0, 4, 5, 3], [3, 0, 4, 5], [0, 2, 3, 0],
]
MAJOR = [0, 2, 4, 5, 7, 9, 11]
PENTA = [0, 2, 4, 7, 9]


def pick_library_track(music_dir: str, recent: list[str]) -> tuple[str, str] | None:
    files = [f for f in glob.glob(os.path.join(music_dir, "**", "*"), recursive=True) if f.lower().endswith(AUDIO_EXT)]
    if not files:
        return None
    fresh = [f for f in files if os.path.basename(f) not in recent[-max(len(files) // 2, 1):]] or files
    track = random.choice(fresh)
    credits = {}
    cpath = os.path.join(music_dir, "credits.json")
    if os.path.exists(cpath):
        credits = json.load(open(cpath, encoding="utf-8"))
    credit = credits.get(os.path.basename(track), "")
    return track, credit


def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _env(n: int, attack: float, release: float) -> np.ndarray:
    e = np.ones(n)
    a, r = int(attack * SR), int(release * SR)
    a, r = min(a, n // 2), min(r, n // 2)
    e[:a] = np.linspace(0, 1, a) ** 2
    e[n - r:] = np.linspace(1, 0, r) ** 2
    return e


def _pad_note(freq: float, n: int, rng: random.Random) -> np.ndarray:
    t = np.arange(n) / SR
    out = np.zeros(n)
    for detune in (-0.12, 0.0, 0.11):  # hafif detune ile koro etkisi
        f = freq * 2 ** (detune / 12)
        for h, amp in ((1, 1.0), (2, 0.35), (3, 0.12), (4, 0.05)):
            out += amp * np.sin(2 * np.pi * f * h * t + rng.random() * 6.28)
    lfo = 0.85 + 0.15 * np.sin(2 * np.pi * rng.uniform(0.05, 0.15) * t)
    return out * lfo


def _bell(freq: float, dur: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * freq * 2.0 * t) + 0.08 * np.sin(2 * np.pi * freq * 3.01 * t)
    env = np.exp(-t * 1.6) * np.minimum(t / 0.01, 1)
    return tone * env


MODES = {  # farklı duygu renkleri
    "major": [0, 2, 4, 5, 7, 9, 11],
    "lydian": [0, 2, 4, 6, 7, 9, 11],
    "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "dorian": [0, 2, 3, 5, 7, 9, 10],
    "minor": [0, 2, 3, 5, 7, 8, 10],
}
STYLES = ["ambient", "piano", "kalimba", "lofi", "ocean", "strings"]


def _pluck(freq: float, dur: float, bright: float = 0.3, decay: float = 2.2) -> np.ndarray:
    """Yumuşak piyano/kalimba benzeri vuruşlu nota."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    tone = (np.sin(2 * np.pi * freq * t) + bright * np.sin(2 * np.pi * freq * 2 * t) * np.exp(-t * 3)
            + bright * 0.4 * np.sin(2 * np.pi * freq * 3 * t) * np.exp(-t * 5))
    return tone * np.exp(-t * decay) * np.minimum(t / 0.006, 1)


def _noise_bed(n: int, rng: random.Random, kind: str) -> np.ndarray:
    """Okyanus/yağmur hissi: filtrelenmiş gürültü, okyanusta yavaş dalgalanma."""
    nr = np.random.default_rng(rng.randint(0, 2**31))
    w = nr.standard_normal(n)
    k = 60 if kind == "ocean" else 12
    w = np.convolve(w, np.ones(k) / k, mode="same")  # kaba alçak geçiren
    if kind == "ocean":
        t = np.arange(n) / SR
        w *= 0.35 + 0.65 * (0.5 + 0.5 * np.sin(2 * np.pi * t / rng.uniform(7, 11))) ** 2
    return w / (np.max(np.abs(w)) + 1e-9)


def _drums(n: int, bpm: float, rng: random.Random) -> np.ndarray:
    """Çok yumuşak lo-fi ritim: tok kick + hafif hi-hat."""
    out = np.zeros(n)
    beat = 60 / bpm
    kick_len = int(0.35 * SR)
    tk = np.arange(kick_len) / SR
    kick = np.sin(2 * np.pi * (55 + 60 * np.exp(-tk * 25)) * tk) * np.exp(-tk * 9)
    nr = np.random.default_rng(rng.randint(0, 2**31))
    hat_len = int(0.05 * SR)
    hat = np.diff(nr.standard_normal(hat_len + 1)) * np.exp(-np.arange(hat_len) / SR * 90) * 0.25
    t, i = 0.0, 0
    while t < n / SR - 0.4:
        s = int(t * SR)
        if i % 4 in (0, 2) or (i % 8 == 7 and rng.random() < 0.5):
            e = min(n, s + kick_len); out[s:e] += kick[: e - s] * 0.8
        if i % 2 == 1:
            hs = s + int(rng.uniform(0, 0.02) * SR)  # hafif "swing"
            e = min(n, hs + hat_len); out[hs:e] += hat[: e - hs]
        t += beat / 2 * 1
        i += 1
    return out


def generate_ambient(out_wav: str, seconds: float, seed: int | None = None, style: str | None = None) -> str:
    """Her çağrıda farklı tarz, gam, ton, tempo ve tını ile özgün sakin müzik üretir."""
    rng = random.Random(seed)
    style = style or rng.choice(STYLES)
    scale = MODES[rng.choice(list(MODES))]
    n = int(seconds * SR)
    root = rng.choice([45, 46, 48, 50, 51, 53, 55, 57])
    prog = rng.choice(PROGRESSIONS)
    bpm = rng.uniform(62, 84)
    bar = 4 * 60 / bpm
    bars_per_chord = rng.choice([1, 2]) if style in ("piano", "kalimba", "lofi") else 2
    chord_len = bar * bars_per_chord if style in ("piano", "kalimba", "lofi") else rng.uniform(6.5, 9.0)
    n_chords = max(2, int(np.ceil(seconds / chord_len)))
    L, R = np.zeros(n), np.zeros(n)
    pad_level = {"ambient": 1.0, "ocean": 0.8, "strings": 1.1, "piano": 0.35, "kalimba": 0.3, "lofi": 0.45}[style]

    def chord_notes(deg: int) -> list[int]:
        return [root + scale[(deg + k) % 7] + 12 * ((deg + k) // 7) for k in (0, 2, 4, 6)]

    for b in range(n_chords):
        notes = chord_notes(prog[b % len(prog)])
        s = int(b * chord_len * SR)
        if s >= n:
            break
        length = int(min(chord_len * 1.35 * SR, n - s))
        if pad_level:
            att = 2.5 if style == "strings" else 1.6
            chord = sum(_pad_note(_hz(m + (12 if style == "strings" else 0)), length, rng) for m in notes[:3 if style == "strings" else 4])
            chord *= _env(length, att, 2.0) * pad_level
            L[s:s + length] += chord * 0.9
            R[s:s + length] += chord
        bass = np.sin(2 * np.pi * _hz(notes[0] - 12) * np.arange(length) / SR) * _env(length, 0.8, 1.5)
        L[s:s + length] += bass * 0.8
        R[s:s + length] += bass * 0.8

        if style in ("piano", "kalimba", "lofi"):
            # bozuk akor (arpej) + ara sıra melodi notası
            step = 60 / bpm / (2 if style == "kalimba" else 1)
            pattern = rng.choice([[0, 1, 2, 3, 2, 1], [0, 2, 1, 3], [0, 1, 2, 1, 3, 1, 2, 1], [0, 2, 3, 2]])
            t = 0.0; k = 0
            while t < chord_len - 0.05:
                m = notes[pattern[k % len(pattern)]] + (24 if style == "kalimba" else 12)
                if style == "kalimba":
                    note = _pluck(_hz(m), 2.0, bright=0.15, decay=2.8) * 0.55
                else:
                    note = _pluck(_hz(m), 3.0, bright=0.35, decay=1.6) * 0.6
                ss = s + int(t * SR); e = min(n, ss + len(note)); pan = rng.uniform(0.35, 0.65)
                if ss < n:
                    L[ss:e] += note[: e - ss] * (1 - pan) * 2; R[ss:e] += note[: e - ss] * pan * 2
                t += step * rng.choice([1, 1, 1, 2]); k += 1

    if style in ("ambient", "ocean", "strings"):
        t = rng.uniform(1.0, 2.5)
        while t < seconds - 2:
            m = root + 24 + rng.choice(PENTA) + rng.choice([0, 0, 12])
            bell = _bell(_hz(m), 3.5) * rng.uniform(0.2, 0.45)
            s = int(t * SR); e = min(n, s + len(bell)); pan = rng.uniform(0.2, 0.8)
            L[s:e] += bell[: e - s] * (1 - pan) * 2; R[s:e] += bell[: e - s] * pan * 2
            t += rng.choice([0.8, 1.2, 1.6, 2.4, 3.2, 4.0])

    peak = max(np.max(np.abs(L)), np.max(np.abs(R))) + 1e-9
    L /= peak; R /= peak
    if style == "lofi":
        d = _drums(n, bpm, rng) * 0.45
        L += d; R += d
    if style == "ocean" or (style == "ambient" and rng.random() < 0.3):
        bed = _noise_bed(n, rng, "ocean" if style == "ocean" else "rain") * (0.13 if style == "ocean" else 0.07)
        L += bed; R += np.roll(bed, 800)

    st = np.stack([L, R], axis=1)
    st /= np.max(np.abs(st)) + 1e-9
    st *= 0.6
    raw = out_wav + ".raw.wav"
    with wave.open(raw, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype(np.int16).tobytes())
    echo = {"ambient": "90|170|310|520:0.35|0.25|0.18|0.12", "ocean": "90|170|310|520:0.35|0.25|0.18|0.12",
            "strings": "120|240|420:0.35|0.25|0.15", "piano": "70|160:0.25|0.12", "kalimba": "110|230:0.3|0.15",
            "lofi": "60:0.15"}[style]
    lp = {"lofi": 3800, "piano": 6000, "kalimba": 7000}.get(style, 5200)
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", raw, "-af",
        f"lowpass=f={lp},aecho=0.8:0.75:{echo},"
        f"afade=t=in:d=1.5,afade=t=out:st={max(seconds - 2.5, 0):.2f}:d=2.5,loudnorm=I=-18:TP=-2",
        "-ar", str(SR), out_wav,
    ], check=True)
    os.remove(raw)
    return out_wav


def _dur(path: str) -> float:
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], text=True)
    return float(out.strip())


def playlist(music_dir: str, total: float, workdir: str, piece: float = 240.0) -> tuple[list[str], list[str]]:
    """Uzun video için toplam süreyi dolduran parça listesi ve atıf satırları."""
    files = [f for f in glob.glob(os.path.join(music_dir, "**", "*"), recursive=True) if f.lower().endswith(AUDIO_EXT)]
    tracks, credits, acc = [], [], 0.0
    if files:
        cpath = os.path.join(music_dir, "credits.json")
        cmap = json.load(open(cpath, encoding="utf-8")) if os.path.exists(cpath) else {}
        order: list[str] = []
        while acc < total + 10:
            if not order:
                order = random.sample(files, len(files))
            f = order.pop()
            tracks.append(f)
            acc += _dur(f) - 4
            c = cmap.get(os.path.basename(f))
            if c and c not in credits:
                credits.append(c)
        return tracks, credits
    k = 0
    while acc < total + 10:
        tracks.append(generate_ambient(os.path.join(workdir, f"amb{k:02d}.wav"), piece, seed=random.randint(0, 10**9)))
        acc += piece - 4
        k += 1
    return tracks, credits
