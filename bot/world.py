"""Her Short için tohumdan (seed) üretilen dünya: sahne, renkler, isim, olaylar, başlık ve açıklama.

Aynı gün + saat her zaman aynı dünyayı verir (yeniden çalıştırmada tutarlı).
Bir gün içinde 8 sahne türü 3'er kez geçer ve aynı tür arka arkaya gelmez.
"""
from __future__ import annotations

import hashlib
import random
from datetime import date

SCENES = ["nebula", "galaxy", "islands", "ring", "crystal", "aurora", "blackhole", "jelly"]

PALETTES = [
    {"top": "#0b0420", "bottom": "#1c0b3e", "neb": ["#7b3fe4", "#e0409a", "#3a7bff"]},
    {"top": "#02121c", "bottom": "#073046", "neb": ["#18c6b3", "#2a7fff", "#9b5cff"]},
    {"top": "#150308", "bottom": "#2e0b16", "neb": ["#ff6a3d", "#ff2e88", "#ffb84d"]},
    {"top": "#030a1c", "bottom": "#0e2050", "neb": ["#7fd8ff", "#a98bff", "#e8f4ff"]},
    {"top": "#020f0a", "bottom": "#08301f", "neb": ["#2ee59d", "#1bb6ff", "#d4ff5a"]},
    {"top": "#12041a", "bottom": "#2c0c36", "neb": ["#ff7ad9", "#ffb3a7", "#8a6bff"]},
    {"top": "#06061a", "bottom": "#151842", "neb": ["#5b7cff", "#38e8ff", "#ff9b6b"]},
]

SYL1 = ["Ve", "Ora", "Ze", "Kai", "Ny", "Lu", "Sa", "E", "Ix", "Mo", "Tha", "Qu", "Ri", "Ae", "O", "Dra", "Si", "Va", "Ce", "Ely"]
SYL2 = ["l", "r", "n", "th", "s", "v", "m", "nd", "lv", "x", "z"]
SYL3 = ["ora", "ion", "ara", "ix", "eth", "os", "yra", "un", "ia", "ena", "is", "ade", "uma", "ira"]

HOOKS = {
    "tr": [
        "Bu dünyayı daha önce kimse görmedi",
        "Lumo yine kayboldu ve bunu buldu",
        "Burada yerçekimi yok",
        "Samanyolu'nun en uzak köşesi",
        "Bu ışıklar canlı olabilir mi?",
        "Uyumadan önce bunu izle",
        "Lumo bu gezegene ilk kez geliyor",
        "Evrenin sakladığı yer",
        "Haritalarda olmayan bir dünya",
        "Burada zaman daha yavaş akıyor",
        "Gökyüzünün ötesinde ne var?",
        "Bu sessizliği duyuyor musun?",
    ],
    "en": [
        "No one has ever seen this world",
        "Lumo got lost and found this",
        "There is no gravity here",
        "The farthest corner of the Milky Way",
        "Are these lights alive?",
        "Watch this before you sleep",
        "Lumo's first time on this planet",
        "The place the universe hid",
        "A world that is on no map",
        "Time flows slower here",
        "What lies beyond the sky?",
        "Can you hear this silence?",
    ],
}

LABEL = {
    "tr": {"nebula": "Nebulası", "galaxy": "Galaksisi", "islands": "Uçan Adaları", "ring": "Halkalı Gezegeni",
           "crystal": "Kristal Vadisi", "aurora": "Işık Perdeleri", "blackhole": "Kara Deliği", "jelly": "Işık Denizi"},
    "en": {"nebula": "Nebula", "galaxy": "Galaxy", "islands": "Floating Isles", "ring": "Ringed World",
           "crystal": "Crystal Valley", "aurora": "Aurora Veil", "blackhole": "Black Hole", "jelly": "Sea of Light"},
}

TEXT = {
    "tr": {"world": "DÜNYA", "next": "1 saat sonra yeni dünya", "follow": "Lumo ve Nova'yı takip et"},
    "en": {"world": "WORLD", "next": "A new world in 1 hour", "follow": "Follow Lumo & Nova"},
}

STORIES = ["mountains", "ocean", "forest", "escape"]
SKY_NAMES = ["day", "sunset", "dusk", "night", "rose"]
STORY_HOOKS = {
    "tr": {
        "mountains": ["Lumo ve Nova dağların arasından geçiyor!", "Lumo dağların arasından geçiyor!", "Bu dağlar hangi gezegende?", "Lumo zirvelerin üstünde takla atıyor", "Hiçbir haritada olmayan dağlar"],
        "ocean": ["Lumo ve Nova okyanusa daldı!", "Lumo uzay okyanusuna daldı!", "Bu denizin dibinde ne var?", "Lumo ilk kez yüzüyor", "Başka bir gezegenin okyanusu"],
        "forest": ["Lumo ve Nova meyve topluyor!", "Lumo yıldız meyveleri topluyor", "Bu ağaçlar ışık saçıyor!", "Kaç meyve toplayacak?", "Uzaylı ormanında bir gezinti"],
        "escape": ["Lumo ve Nova meteorlardan kaçıyor!", "Lumo meteorlardan kaçıyor!", "Gökyüzü yanıyor, kaç Lumo!", "Kıl payı kurtuldu!", "Meteor yağmuruna yakalandı"],
    },
    "en": {
        "mountains": ["Lumo and Nova fly through the mountains!", "Lumo flies between the mountains!", "Which planet are these mountains on?", "Lumo does flips over the peaks", "Mountains on no map"],
        "ocean": ["Lumo and Nova dive into the ocean!", "Lumo dives into a space ocean!", "What's at the bottom of this sea?", "Lumo swims for the first time", "An ocean on another planet"],
        "forest": ["Lumo and Nova collect star fruits!", "Lumo collects star fruits", "These trees are glowing!", "How many fruits will Lumo get?", "A walk through an alien forest"],
        "escape": ["Lumo and Nova escape the meteors!", "Lumo escapes a meteor shower!", "The sky is on fire, run Lumo!", "That was close!", "Caught in a meteor storm"],
    },
}
STORY_LABEL = {
    "tr": {"mountains": "Dağları", "ocean": "Okyanusu", "forest": "Ormanı", "escape": "Kanyonu"},
    "en": {"mountains": "Mountains", "ocean": "Ocean", "forest": "Forest", "escape": "Canyon"},
}

CALM_STYLES = ["ambient", "ambient", "strings", "kalimba", "piano"]
FUN_STYLES = ["chiptune", "pop", "funk", "latin", "cartoon", "synthwave", "disco", "ska"]


def _seed(*parts) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16)


def plan_day(day: date, lang: str = "tr", count: int = 24, salt: str = "lumo", music: str = "fun", style: str = "adventure") -> list[dict]:
    r = random.Random(_seed(salt, day.isoformat(), "plan"))
    reps = -(-count // len(SCENES))
    for _ in range(200):
        scenes = (SCENES * reps)[:count]
        r.shuffle(scenes)
        if all(scenes[i] != scenes[i + 1] for i in range(count - 1)):
            break
    hooks = list(range(len(HOOKS["tr"])))
    r.shuffle(hooks)
    styles = FUN_STYLES[:] if music == "fun" else CALM_STYLES[:]
    pool = []
    while len(pool) < count:
        chunk = styles[:]
        r.shuffle(chunk)
        if pool and chunk[0] == pool[-1]:
            chunk.append(chunk.pop(0))
        pool += chunk
    stories = []
    while len(stories) < count:
        ch = STORIES[:]
        r.shuffle(ch)
        if stories and ch[0] == stories[-1]:
            ch.append(ch.pop(0))
        stories += ch
    worlds, prev_pal = [], -1
    for h in range(count):
        wr = random.Random(_seed(salt, day.isoformat(), h))
        pal = wr.randrange(len(PALETTES))
        if pal == prev_pal:
            pal = (pal + 1) % len(PALETTES)
        prev_pal = pal
        name = wr.choice(SYL1) + wr.choice(SYL2) + wr.choice(SYL3)
        scene = scenes[h]
        w = {
            "hour": h,
            "seed": _seed(salt, day.isoformat(), h, "render"),
            "scene": scene,
            "palette": PALETTES[pal],
            "name": name,
            "number": wr.randint(1000, 9999),
            "hook": hooks[h % len(hooks)],
            "duration": round(wr.uniform(21, 27), 1),
            "whale": wr.random() < 0.35 and scene not in ("blackhole",),
            "planet": wr.random() < 0.55 and scene not in ("ring", "blackhole"),
            "music_style": pool[h],
            "lang": lang,
        }
        w["place"] = f"{name} {LABEL[lang][scene]}"
        w["hook_text"] = HOOKS[lang][w["hook"]]
        if style == "adventure":
            story = stories[h]
            w["story"] = story
            w["sky"] = wr.choice(SKY_NAMES)
            w["place"] = f"{name} {STORY_LABEL[lang][story]}"
            w["hook_text"] = wr.choice(STORY_HOOKS[lang][story])
            w["duration"] = round(wr.uniform(20, 25), 1)
        worlds.append(w)
    return worlds


def metadata(w: dict) -> dict:
    lang, place, num = w["lang"], w["place"], w["number"]
    hook = w.get("hook_text") or HOOKS[lang][w["hook"]]
    r = random.Random(w["seed"] ^ 0x5EED)
    if lang == "tr":
        title = r.choice([
            f"{hook} 🌌 {place}",
            f"{hook}{'' if hook.endswith('?') else '…'} ✨ Dünya #{num}",
            f"Lumo ve Nova {place} içinde 🌌",
        ])
        desc = (
            f"Dünya #{num}: {place}\n\n"
            "Lumo ve arkadaşı Nova, galaksiler arasında süzülen iki küçük gezgin. Her saat başı yeni, bilinmeyen bir dünyaya uğruyorlar.\n"
            "Bir sonraki dünya 1 saat sonra. Kaçırmamak için abone ol ✨\n\n"
            "#uzay #galaksi #samanyolu #evren #lumo #nova #shorts"
        )
        tags = ["uzay", "galaksi", "samanyolu", "evren", "nebula", "lumo", "rahatlatıcı", "space", "galaxy", "shorts"]
    else:
        title = r.choice([
            f"{hook} 🌌 {place}",
            f"{hook}{'' if hook.endswith('?') else '…'} ✨ World #{num}",
            f"Lumo & Nova in the {place} 🌌",
        ])
        desc = (
            f"World #{num}: {place}\n\n"
            "Lumo and their friend Nova are two tiny travelers drifting between galaxies, visiting a new unknown world every hour.\n"
            "The next world arrives in 1 hour. Subscribe so you don't miss it ✨\n\n"
            "#space #galaxy #milkyway #universe #lumo #shorts"
        )
        tags = ["space", "galaxy", "milky way", "universe", "nebula", "lumo", "relaxing", "cosmic", "shorts"]
    return {"title": (title + " #shorts")[:100], "description": desc, "tags": tags}
