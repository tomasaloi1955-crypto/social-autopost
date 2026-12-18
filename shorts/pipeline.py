#!/usr/bin/env python3
"""
Полный цикл шортс-завода.

    python pipeline.py check     # есть ли работа (без ffmpeg); печатает work=yes|no
    python pipeline.py run       # забрать файлы из бота, собрать ролики, выложить один
    python pipeline.py intake    # только забрать файлы и собрать
    python pipeline.py publish   # только выложить следующий ролик

Запускается 2 раза в день (не чаще!), чтобы GitHub не счёл репозиторий сервером.

Что вы отправляете своему боту (только с вашего аккаунта, OWNER_CHAT_ID):
    голосовое / аудио      -> озвучка следующего ролика без озвучки
                              (или нужного: напишите в подписи номер, например "3",
                               либо отправьте перед голосовым сообщение "3")
    кружок                 -> новый аватар для всех роликов
    видео / файл с видео   -> запись экрана; в подписи — имя из scenarios.json
                              (например "bot_reply"), без подписи — следующая недостающая
    /status                -> что в очереди

Секреты (переменные окружения / GitHub Secrets) — площадка включается, если её секреты заданы:
    TG_BOT_TOKEN, OWNER_CHAT_ID                    обязательно
    TG_CHANNEL_ID                                  ваш Telegram-канал (@name или -100…)
    PEXELS_API_KEY                                 стоки
    YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN   YouTube Shorts
    THREADS_USER_ID, THREADS_TOKEN                 Threads
    IG_USER_ID, IG_TOKEN                           Instagram Reels
    PUBLIC_BASE_URL   откуда Threads/Instagram скачивают видео, по умолчанию
                      https://raw.githubusercontent.com/<репозиторий>/<ветка>
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

import assemble

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state.json"


def env(name):
    v = os.environ.get(name, "").strip()
    return v or None


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"offset": 0, "pending_id": None, "queue": []}


def save_state(st):
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def scenarios():
    return json.loads((ROOT / "scenarios.json").read_text(encoding="utf-8"))


# ---------------- Telegram ----------------
def tg(method, **kw):
    token = env("TG_BOT_TOKEN")
    files = kw.pop("files", None)
    url = f"https://api.telegram.org/bot{token}/{method}"
    # Чтение (getMe, getUpdates, getFile) повторяем при обрыве связи: 17 дек запуск упал
    # из-за одного "Connection reset by peer". Отправку не повторяем, чтобы не было дублей.
    tries = 3 if method.startswith("get") and not files else 1
    for attempt in range(1, tries + 1):
        try:
            r = requests.post(url, data=kw, files=files, timeout=120)
            break
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            if attempt == tries:
                raise
            print(f"Telegram {method}: обрыв связи ({e.__class__.__name__}), повтор {attempt}/{tries - 1}")
            time.sleep(5 * attempt)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram {method}: {data}")
    return data["result"]


def tg_download(file_id, dst):
    token = env("TG_BOT_TOKEN")
    info = tg("getFile", file_id=file_id)
    url = f"https://api.telegram.org/file/bot{token}/{info['file_path']}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(dst, "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
    return dst


def say(text):
    try:
        tg("sendMessage", chat_id=env("OWNER_CHAT_ID"), text=text)
    except Exception as e:  # уведомление не должно ронять конвейер
        print("notify failed:", e)


# ---------------- приём файлов ----------------
def has_voice(n):
    return assemble.find_file(assemble.VOICE_DIR, f"voice_{n:02d}") is not None


def next_voice_id(scs):
    for sc in scs:
        if not has_voice(sc["id"]):
            return sc["id"]
    return None


def screen_names(scs):
    out = []
    for sc in scs:
        for s in sc["segments"]:
            if s["type"] == "screen" and s["file"] not in out:
                out.append(s["file"])
    return out


def intake():
    st = load_state()
    scs = scenarios()
    ids = {sc["id"] for sc in scs}
    owner = str(env("OWNER_CHAT_ID"))
    updates = tg("getUpdates", offset=st["offset"], timeout=0, allowed_updates='["message"]')
    for u in updates:
        st["offset"] = u["update_id"] + 1
        m = u.get("message") or {}
        if str(m.get("chat", {}).get("id")) != owner:
            print("сообщение не от владельца, пропускаю (chat id не совпал с OWNER_CHAT_ID)")
            continue
        text = (m.get("text") or m.get("caption") or "").strip()
        num = int(text) if re.fullmatch(r"\d{1,3}", text) else None

        if m.get("text"):
            if text == "/start":
                say("Привет! Это шортс-завод. Присылайте голосовые по сценариям, кружок и записи экрана. "
                    "Я забираю их в 11:17 и 18:17 и отвечаю здесь. /status — что в очереди.")
            elif text == "/status":
                q = [f"{x['id']}: " + ", ".join(sorted(x.get("done", []))) for x in st["queue"]]
                miss = [sc["id"] for sc in scs if not has_voice(sc["id"])]
                say("Очередь:\n" + ("\n".join(q) or "пусто") + f"\nНет озвучки: {miss or 'все есть'}")
            elif num in ids:
                st["pending_id"] = num
                say(f"Жду озвучку для ролика №{num}")
            continue

        media = m.get("voice") or m.get("audio")
        if media is None and m.get("document", {}).get("mime_type", "").startswith("audio"):
            media = m["document"]
        if media:
            vid = num if num in ids else (st.get("pending_id") or next_voice_id(scs))
            st["pending_id"] = None
            if vid is None:
                say("Озвучки есть для всех сценариев. Добавьте новые сценарии в scenarios.json.")
                continue
            for old in assemble.VOICE_DIR.glob(f"voice_{vid:02d}.*"):
                old.unlink()
            ext = ".ogg" if m.get("voice") else Path(media.get("file_name", "a.mp3")).suffix or ".mp3"
            tg_download(media["file_id"], assemble.VOICE_DIR / f"voice_{vid:02d}{ext}")
            (assemble.OUT_DIR / f"video_{vid:02d}.mp4").unlink(missing_ok=True)  # пересобрать
            say(f"Озвучка для ролика №{vid} принята, собираю.")
            continue

        if m.get("video_note"):
            for old in assemble.AVATAR_DIR.glob("*.*"):
                old.unlink()
            tg_download(m["video_note"]["file_id"], assemble.AVATAR_DIR / "avatar.mp4")
            say("Новый кружок сохранён. Он будет во всех следующих роликах.")
            continue

        vmedia = m.get("video")
        if vmedia is None and m.get("document", {}).get("mime_type", "").startswith("video"):
            vmedia = m["document"]
        if vmedia:
            names = screen_names(scs)
            if text:
                name = text if text.endswith(".mp4") else text + ".mp4"
            else:
                name = next((n for n in names if not (assemble.SCREEN_DIR / n).exists()), None)
            if not name:
                say("Все записи экрана уже есть. Чтобы заменить, отправьте видео с именем в подписи.")
                continue
            if vmedia.get("file_size", 0) > 20 * 1024 * 1024:
                say(f"Видео больше 20 МБ, Telegram-бот его не скачает. Сожмите и отправьте ещё раз.")
                continue
            tg_download(vmedia["file_id"], assemble.SCREEN_DIR / name)
            say(f"Запись экрана сохранена как {name}.")
            continue

    # сборка: всё, у чего есть озвучка, но ещё нет готового ролика
    built, failed = [], []
    for sc in scs:
        n = sc["id"]
        if has_voice(n) and not (assemble.OUT_DIR / f"video_{n:02d}.mp4").exists():
            try:
                assemble.build(sc)
                st["queue"] = [x for x in st["queue"] if x["id"] != n]
                st["queue"].append({"id": n, "done": []})
                built.append(str(n))
            except Exception as e:
                failed.append(f"№{n}: {e}")
    if built or failed:   # один отчёт за запуск, а не сообщение на каждый ролик
        lines = []
        if built:
            lines.append("Собраны ролики № " + ", ".join(built) + f". В очереди: {len(st['queue'])}.")
        if failed:
            lines.append("Не собрались: " + "; ".join(failed))
        say("\n".join(lines))
    save_state(st)


# ---------------- публикация ----------------
def public_url(path):
    base = env("PUBLIC_BASE_URL")
    if not base:
        repo, ref = env("GITHUB_REPOSITORY"), env("GITHUB_REF_NAME") or "main"
        base = f"https://raw.githubusercontent.com/{repo}/{ref}"
    repo_root = Path(env("GITHUB_WORKSPACE") or ROOT)
    return f"{base.rstrip('/')}/{path.resolve().relative_to(repo_root.resolve()).as_posix()}"


def pub_telegram(video, caption):
    with open(video, "rb") as fh:
        tg("sendVideo", chat_id=env("TG_CHANNEL_ID"), caption=caption[:1024],
           supports_streaming="true", width=1080, height=1920, files={"video": fh})


def pub_youtube(video, caption):
    tok = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": env("YT_CLIENT_ID"), "client_secret": env("YT_CLIENT_SECRET"),
        "refresh_token": env("YT_REFRESH_TOKEN"), "grant_type": "refresh_token"}, timeout=30)
    tok.raise_for_status()
    auth = {"Authorization": f"Bearer {tok.json()['access_token']}"}
    first = re.split(r"(?<=[.!?])\s|#", caption)[0].strip() or "Автоматизация"
    title = (first[:90] + " #shorts").strip()
    meta = {"snippet": {"title": title, "description": caption, "categoryId": "28"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}}
    init = requests.post(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        headers={**auth, "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": "video/mp4"}, json=meta, timeout=60)
    init.raise_for_status()
    with open(video, "rb") as fh:
        up = requests.put(init.headers["Location"], headers={**auth, "Content-Type": "video/mp4"},
                          data=fh, timeout=600)
    up.raise_for_status()


def wait_container(url, params, field, ok, bad, tries=40):
    for _ in range(tries):
        r = requests.get(url, params=params, timeout=30).json()
        s = r.get(field)
        if s in ok:
            return
        if s in bad:
            raise RuntimeError(f"обработка не удалась: {r}")
        time.sleep(15)
    raise RuntimeError("обработка видео не закончилась за 10 минут")


def pub_threads(video, caption):
    uid, token = env("THREADS_USER_ID"), env("THREADS_TOKEN")
    base = "https://graph.threads.net/v1.0"
    r = requests.post(f"{base}/{uid}/threads", params={
        "media_type": "VIDEO", "video_url": public_url(video), "text": caption[:500],
        "access_token": token}, timeout=60)
    r.raise_for_status()
    cid = r.json()["id"]
    wait_container(f"{base}/{cid}", {"fields": "status,error_message", "access_token": token},
                   "status", {"FINISHED"}, {"ERROR", "EXPIRED"})
    requests.post(f"{base}/{uid}/threads_publish",
                  params={"creation_id": cid, "access_token": token}, timeout=60).raise_for_status()


def pub_instagram(video, caption):
    uid, token = env("IG_USER_ID"), env("IG_TOKEN")
    # вход через Instagram Login -> graph.instagram.com (как в main.py этого репозитория)
    base = env("IG_GRAPH_BASE") or "https://graph.instagram.com/v21.0"
    r = requests.post(f"{base}/{uid}/media", data={
        "media_type": "REELS", "video_url": public_url(video), "caption": caption[:2200],
        "share_to_feed": "true", "access_token": token}, timeout=60)
    r.raise_for_status()
    cid = r.json()["id"]
    wait_container(f"{base}/{cid}", {"fields": "status_code,status", "access_token": token},
                   "status_code", {"FINISHED"}, {"ERROR", "EXPIRED"})
    requests.post(f"{base}/{uid}/media_publish",
                  data={"creation_id": cid, "access_token": token}, timeout=60).raise_for_status()


def pub_tiktok_handoff(video, caption):
    """TikTok: бот присылает вам готовый ролик и подпись — выложить в 2 нажатия."""
    with open(video, "rb") as fh:
        tg("sendVideo", chat_id=env("OWNER_CHAT_ID"),
           caption=("Для TikTok — сохраните и выложите:\n\n" + caption)[:1024],
           supports_streaming="true", files={"video": fh})


PLATFORMS = [
    ("telegram", ("TG_CHANNEL_ID",), pub_telegram),
    ("youtube", ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"), pub_youtube),
    ("threads", ("THREADS_USER_ID", "THREADS_TOKEN"), pub_threads),
    ("instagram", ("IG_USER_ID", "IG_TOKEN"), pub_instagram),
    ("tiktok", (), pub_tiktok_handoff),
]


def publish():
    st = load_state()
    if st.get("paused"):
        print("публикация на паузе (state.json: paused=true)")
        return
    if not st["queue"]:
        say("Очередь пуста: пришлите новые озвучки боту.")
        return
    item = st["queue"][0]
    n = item["id"]
    video = assemble.OUT_DIR / f"video_{n:02d}.mp4"
    cap_file = assemble.OUT_DIR / f"video_{n:02d}.txt"
    caption = cap_file.read_text(encoding="utf-8") if cap_file.exists() else ""
    report = []
    for name, keys, fn in PLATFORMS:
        if name in item["done"] or not all(env(k) for k in keys):
            continue
        try:
            fn(video, caption)
            item["done"].append(name)
            report.append(f"✅ {name}")
        except Exception as e:
            report.append(f"❌ {name}: {str(e)[:200]}")
    enabled = [p for p, keys, _ in PLATFORMS if all(env(k) for k in keys)]
    if all(p in item["done"] for p in enabled):
        st["queue"].pop(0)
        report.append(f"Ролик №{n} опубликован везде. В очереди осталось: {len(st['queue'])}.")
    else:
        report.append(f"Ролик №{n}: неудачные площадки повторю в следующий раз.")
    save_state(st)
    say("\n".join(report))


def check():
    """Есть ли что делать: новые сообщения боту или ролики в очереди."""
    st = load_state()
    me = tg("getMe")
    print(f"bot=@{me.get('username')} ({me.get('first_name')})")
    pending = tg("getUpdates", offset=st["offset"], timeout=0, limit=1,
                 allowed_updates='["message"]')
    unbuilt = any(has_voice(sc["id"]) and not (assemble.OUT_DIR / f"video_{sc['id']:02d}.mp4").exists()
                  for sc in scenarios())
    work = bool(pending) or bool(st["queue"]) or unbuilt
    print(f"work={'yes' if work else 'no'}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as fh:
            fh.write(f"work={'yes' if work else 'no'}\n")


def whoami():
    """Проверка подключений без публикации: какие аккаунты стоят за токенами."""
    def show(name, fn):
        try:
            print(f"{name}: {fn()}")
        except Exception as e:
            print(f"{name}: ОШИБКА {str(e)[:200]}")
    show("telegram-бот", lambda: "@" + tg("getMe")["username"])
    if env("TG_CHANNEL_ID"):
        show("telegram-канал", lambda: tg("getChat", chat_id=env("TG_CHANNEL_ID")).get("title"))
    if env("IG_TOKEN"):
        show("instagram", lambda: requests.get("https://graph.instagram.com/v21.0/me",
             params={"fields": "username,account_type", "access_token": env("IG_TOKEN")}, timeout=30).json())
    if env("THREADS_TOKEN"):
        show("threads", lambda: requests.get("https://graph.threads.net/v1.0/me",
             params={"fields": "username", "access_token": env("THREADS_TOKEN")}, timeout=30).json())


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "whoami":
        whoami()
    elif mode == "check":
        check()
    elif mode == "run":
        intake()
        publish()
    elif mode == "intake":
        intake()
    elif mode == "publish":
        publish()
    else:
        print(__doc__)
