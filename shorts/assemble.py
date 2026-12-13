#!/usr/bin/env python3
"""
Сборка вертикальных шортсов: ваша озвучка + стоки Pexels + записи экрана
+ субтитры + "кружок" с вами в никабе + тихая музыка.

Запуск:
    python assemble.py            # собрать все ролики из scenarios.json
    python assemble.py 1 3        # собрать только ролики 1 и 3

Структура папок:
    voice/voice_01.mp3 ...        ваши озвучки (mp3, m4a, ogg, wav)
    screen/*.mp4                  ваши записи экрана (имена указаны в scenarios.json)
    avatar/avatar.mp4             видео с вами (кружок)
    music/*.mp3                   фоновая музыка (необязательно)
    out/                          готовые ролики

Переменная окружения PEXELS_API_KEY — бесплатный ключ с pexels.com/api.
"""
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent

# ---------- настройки ----------
W, H, FPS = 1080, 1920, 30
FONT_FILE = os.environ.get("FONT_FILE", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
FONT_NAME = os.environ.get("FONT_NAME", "DejaVu Sans")

AVATAR_SIZE = 340                                   # диаметр кружка, px
AVATAR_POS = os.environ.get("AVATAR_POS", "bottom-right")  # bottom-left | bottom-right | top-right | top-left
AVATAR_MARGIN = 48
AVATAR_BOTTOM_SAFE = 420   # отступ снизу: там подпись и кнопки TikTok/Reels
AVATAR_BORDER = 8          # белая обводка кружка, px (0 = без обводки)
AVATAR_ZOOM = float(os.environ.get("AVATAR_ZOOM", "1.15"))  # приближение: срезает чёрные углы и значок Telegram

SUB_WORDS = 3              # слов в одной строке субтитров
SUB_MARGIN_V = 820         # высота субтитров от низа кадра
MUSIC_VOLUME = 0.10

VOICE_DIR = ROOT / "voice"
SCREEN_DIR = ROOT / "screen"
AVATAR_DIR = ROOT / "avatar"
MUSIC_DIR = ROOT / "music"
CACHE_DIR = ROOT / "stock_cache"
OUT_DIR = ROOT / "out"


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stderr[-3000:])
        raise RuntimeError("ffmpeg error: " + " ".join(map(str, cmd[:6])) + " ...")
    return r.stdout


def duration(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", str(path)])
    return float(out.strip())


def find_file(folder, stem):
    for ext in (".mp3", ".m4a", ".ogg", ".oga", ".wav", ".mp4", ".mov", ".webm"):
        p = folder / f"{stem}{ext}"
        if p.exists():
            return p
    return None


# ---------- стоки Pexels ----------
def pexels_clip(query):
    CACHE_DIR.mkdir(exist_ok=True)
    key = os.environ.get("PEXELS_API_KEY")
    slug = hashlib.md5(query.encode()).hexdigest()[:10]
    cached = sorted(CACHE_DIR.glob(f"{slug}_*.mp4"))
    if cached:
        return random.choice(cached)
    if not key:
        print("PEXELS_API_KEY не задан — стоки пропускаю")
        return None
    r = requests.get("https://api.pexels.com/videos/search",
                     params={"query": query, "orientation": "portrait", "per_page": 6},
                     headers={"Authorization": key}, timeout=30)
    if r.status_code != 200:
        print(f"Pexels ответил {r.status_code}: {r.text[:200]}")
        return None
    videos = r.json().get("videos", [])
    portrait = True
    if not videos:   # вертикальных нет — берём горизонтальные, кадр обрежется по центру
        r = requests.get("https://api.pexels.com/videos/search",
                         params={"query": query, "per_page": 6},
                         headers={"Authorization": key}, timeout=30)
        videos = r.json().get("videos", []) if r.status_code == 200 else []
        portrait = False
    saved = []
    for i, v in enumerate(videos[:3]):
        files = [f for f in v["video_files"]
                 if f.get("height") and f.get("width") and f.get("file_type") == "video/mp4"
                 and ((portrait and f["height"] >= f["width"] and f["height"] >= 1280)
                      or (not portrait and f["height"] >= 720))]
        if not files:
            continue
        best = min(files, key=lambda f: abs(f["height"] - H))
        dst = CACHE_DIR / f"{slug}_{i}.mp4"
        with requests.get(best["link"], stream=True, timeout=120) as resp:
            resp.raise_for_status()
            with open(dst, "wb") as fh:
                for chunk in resp.iter_content(1 << 20):
                    fh.write(chunk)
        saved.append(dst)
    return random.choice(saved) if saved else None


# ---------- отрезки видеоряда ----------
NORM = f"fps={FPS},format=yuv420p,setsar=1"
COVER = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"


def seg_fill(src, dur, dst):
    """Вертикальный сток: заполнить кадр целиком."""
    run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(src), "-t", f"{dur:.3f}",
         "-vf", f"{COVER},{NORM}", "-an", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "22", str(dst)])


def seg_screen(src, dur, dst):
    """Запись экрана: по центру поверх размытого фона."""
    fc = (f"[0:v]split[a][b];[a]{COVER},boxblur=30:3,eq=brightness=-0.15[bg];"
          f"[b]scale={W - 60}:-2:force_original_aspect_ratio=decrease[fg];"
          f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{NORM}[v]")
    run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(src), "-t", f"{dur:.3f}",
         "-filter_complex", fc, "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "22", str(dst)])


def caption_draws(text, tmp, box=False):
    """drawtext по строке (в ffmpeg из Ubuntu перенос строки в textfile рисуется квадратиком)."""
    import textwrap
    lines = []
    for part in text.split("\n"):
        lines += textwrap.wrap(part, 16) or [""]
    longest = max(len(l) for l in lines)
    size = min(96, int((W - 120) / (0.62 * max(longest, 1))))   # строка не вылезает за кадр
    step = int(size * 1.25)
    top = H // 2 - 200 - step * len(lines) // 2
    draws = []
    for i, line in enumerate(lines):
        tf = Path(tmp) / f"t_{hashlib.md5((text + str(i)).encode()).hexdigest()[:8]}.txt"
        tf.write_text(line, encoding="utf-8")
        extra = ":box=1:boxcolor=black@0.45:boxborderw=18" if box else ""
        draws.append(f"drawtext=fontfile='{FONT_FILE}':textfile='{tf}':fontsize={size}:"
                     f"fontcolor=white:x=(w-text_w)/2:y={top + i * step}{extra}")
    return ",".join(draws)


def seg_text(text, dur, dst, tmp):
    """Крупная надпись на тёмном фоне (если стоков нет)."""
    vf = caption_draws(text, tmp) + "," + NORM
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"color=c=0x14121f:s={W}x{H}:r={FPS}:d={dur:.3f}", "-vf", vf,
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", str(dst)])


# запасные стоки про работу за компьютером и ИИ-ботов — вместо пустого фона
BACKUP_QUERIES = ["chatbot smartphone", "chatgpt app", "programmer laptop code",
                  "ai chatbot", "coding laptop", "office work computer", "working on laptop"]


def seg_text_on_stock(text, dur, dst, tmp, salt):
    """Надпись поверх затемнённого стока; без стоков — на тёмном фоне."""
    q = BACKUP_QUERIES[int(hashlib.md5(salt.encode()).hexdigest(), 16) % len(BACKUP_QUERIES)]
    src = pexels_clip(q)
    if not src:
        return seg_text(text, dur, dst, tmp)
    vf = f"{COVER},eq=brightness=-0.28:saturation=0.8," + caption_draws(text, tmp, box=True) + "," + NORM
    run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(src), "-t", f"{dur:.3f}",
         "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", str(dst)])


# ---------- субтитры ----------
def ass_time(t):
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def make_ass(text, total, path):
    """Субтитры по тексту сценария; время — пропорционально длине фраз."""
    words = text.split()
    chunks = [" ".join(words[i:i + SUB_WORDS]) for i in range(0, len(words), SUB_WORDS)]
    weights = [len(c) + 4 for c in chunks]          # +4: паузы между фразами
    scale = (total - 0.3) / sum(weights)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,{FONT_NAME},78,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,60,60,{SUB_MARGIN_V},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    t, lines = 0.15, []
    for c, w in zip(chunks, weights):
        d = w * scale
        lines.append(f"Dialogue: 0,{ass_time(t)},{ass_time(t + d)},Main,,0,0,0,,{c}")
        t += d
    Path(path).write_text(head + "\n".join(lines) + "\n", encoding="utf-8")


# ---------- кружок ----------
def avatar_xy():
    r = AVATAR_SIZE
    x = AVATAR_MARGIN if "left" in AVATAR_POS else W - r - AVATAR_MARGIN
    y = 160 if "top" in AVATAR_POS else H - r - AVATAR_BOTTOM_SAFE
    return x, y


def avatar_filter(idx):
    r = AVATAR_SIZE
    k = (r / 2 - AVATAR_BORDER) / (r / 2)      # доля радиуса внутри обводки
    z = round(r * AVATAR_ZOOM)
    # W/H в geq — размеры текущей плоскости, поэтому круг верен и для цвета
    ring = f"gt(hypot(X-W/2,Y-H/2),W/2*{k:.4f})"
    return (f"[{idx}:v]fps={FPS},scale={z}:{z}:force_original_aspect_ratio=increase,crop={r}:{r},"
            f"format=yuva420p,geq="
            f"lum='if({ring},235,lum(X,Y))':"
            f"cb='if({ring},128,cb(X,Y))':"
            f"cr='if({ring},128,cr(X,Y))':"
            f"a='if(gt(hypot(X-W/2,Y-H/2),W/2),0,255)'[av]")


# ---------- сборка одного ролика ----------
def build(sc):
    num = f"{sc['id']:02d}"
    voice = find_file(VOICE_DIR, f"voice_{num}")
    if not voice:
        print(f"[{num}] нет озвучки voice/voice_{num}.*, пропускаю")
        return None
    total = duration(voice)
    segs = sc["segments"]
    seg_dur = total / len(segs)
    OUT_DIR.mkdir(exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=f"short{num}_")
    try:
        parts = []
        for i, s in enumerate(segs):
            dst = Path(tmp) / f"p{i:02d}.mp4"
            kind = s["type"]
            if kind == "screen":
                src = SCREEN_DIR / s["file"]
                if src.exists():
                    seg_screen(src, seg_dur, dst)
                else:
                    print(f"[{num}] нет записи экрана {src.name}, ставлю сток с надписью")
                    seg_text_on_stock(s.get("fallback", "…"), seg_dur, dst, tmp, f"{num}-{i}")
            elif kind == "stock":
                src = pexels_clip(s["query"])
                if src:
                    seg_fill(src, seg_dur, dst)
                else:
                    print(f"[{num}] сток '{s['query']}' не найден, ставлю запасной")
                    seg_text_on_stock(s.get("fallback", "…"), seg_dur, dst, tmp, f"{num}-{i}")
            else:
                seg_text_on_stock(s["text"], seg_dur, dst, tmp, f"{num}-{i}")
            parts.append(dst)

        lst = Path(tmp) / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts))
        base = Path(tmp) / "base.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
             "-c", "copy", str(base)])

        subs = Path(tmp) / "subs.ass"
        make_ass(sc["voice_text"], total, subs)

        inputs = ["-i", str(base), "-i", str(voice)]
        fc, vlast, n = [], "[0:v]", 2
        avatar = next(iter(sorted(AVATAR_DIR.glob("*.*"))), None) if AVATAR_DIR.exists() else None
        if avatar:
            ad = duration(avatar)
            start = random.uniform(0, max(0.0, ad - total)) if ad > total else 0
            inputs += ["-stream_loop", "-1", "-ss", f"{start:.2f}", "-i", str(avatar)]
            fc.append(avatar_filter(n))
            x, y = avatar_xy()
            fc.append(f"{vlast}[av]overlay={x}:{y}[vo]")
            vlast, n = "[vo]", n + 1
        fc.append(f"{vlast}ass='{subs}'[v]")

        music = sorted(MUSIC_DIR.glob("*.mp3")) if MUSIC_DIR.exists() else []
        if music:
            inputs += ["-stream_loop", "-1", "-i", str(random.choice(music))]
            fc.append(f"[1:a]volume=1.0[va];[{n}:a]volume={MUSIC_VOLUME}[ma];"
                      f"[va][ma]amix=inputs=2:duration=first:normalize=0[a]")
            amap = "[a]"
        else:
            amap = "1:a"

        out = OUT_DIR / f"video_{num}.mp4"
        run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(fc),
             "-map", "[v]", "-map", amap, "-t", f"{total:.3f}",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)])
        (OUT_DIR / f"video_{num}.txt").write_text(sc.get("caption", ""), encoding="utf-8")
        print(f"[{num}] готово: {out.name} ({total:.1f} с)")
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    scenarios = json.loads((ROOT / "scenarios.json").read_text(encoding="utf-8"))
    only = {int(a) for a in sys.argv[1:] if re.fullmatch(r"\d+", a)}
    for sc in scenarios:
        if not only or sc["id"] in only:
            build(sc)


if __name__ == "__main__":
    main()
