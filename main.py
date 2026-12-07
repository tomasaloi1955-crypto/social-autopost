#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
social-autopost — бесплатный аналог n8n-сценария «Автоматизация в Threads!».

Что делает:
  1. Случайно выбирает 1 из 4 тем и генерирует текст поста через Groq (бесплатно).
  2. Посты ТЕКСТОВЫЕ: AI-картинки отключены 18.09.2026 (генератор не давал гарантии,
     что в кадре не окажется человек) — Instagram поэтому пропускается.
  3. Публикует пост в Threads.
  4. Дублирует пост в Telegram.
  5. Ждёт случайный интервал (по умолчанию 29-70 мин) и повторяет.
  6. Соблюдает ночную паузу.
  7. При ошибке шлёт в Telegram сообщение «СБОЙ, ...».

Запуск:  python main.py
"""

import os
import sys
import time
import random
import re
import json
from datetime import datetime, time as dtime

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

import requests


# ------------------------------------------------------------------
#  Загрузка .env (без сторонних библиотек)
# ------------------------------------------------------------------
def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


load_env()


def env(key, default=""):
    return os.environ.get(key, default).strip()


def env_bool(key, default=False):
    return env(key, str(default)).lower() in ("1", "true", "yes", "on")


def env_float(key, default):
    try:
        return float(env(key, str(default)))
    except ValueError:
        return default


def env_int(key, default):
    try:
        return int(env(key, str(default)))
    except ValueError:
        return default


# ------------------------------------------------------------------
#  Темы постов + позиционирование автора
# ------------------------------------------------------------------
def author_block(strong=True):
    """Блок про автора и CTA.
    strong=True  — полноценный оффер (посты-истории про автора);
    strong=False — лёгкое одно-строчное упоминание (новостные посты)."""
    role = env("AUTHOR_ROLE",
               "эксперт по автоматизации бизнеса и рутины с помощью нейросетей")
    tg = env("AUTHOR_TELEGRAM")  # @username или ссылка t.me/...

    if strong:
        promo = (
            f"\n\nAbout the author: я {role}. "
            "Naturally weave in my personal brand as an AI-automation expert. "
            "Make clear, but subtly, that I personally BUILD and SET UP such AI bots and "
            "automations FOR OTHER PEOPLE — for business owners and social-media account "
            "owners who want their posting and routine done automatically. The reader should "
            "feel they can come to me to get the same bot built and connected for them. "
        )
        if tg:
            promo += (
                f"Insert this exact link verbatim into the text: {tg}. "
                "Mention it once, organically, as the place to reach out to me to order or "
                "ask about such a bot. Do NOT make it look like a spammy ad — make the reader "
                "feel they want to go there themselves."
            )
        else:
            promo += (
                "Mention my Telegram from the profile header once, organically, as the place "
                "to reach out to me about building such a bot. Not spammy."
            )
    else:
        promo = (
            f"\n\nAbout the author: я {role}. "
            "At the very end add just ONE short, soft line that I build and connect such "
            "AI automation bots for those who want it — keep it light, do NOT turn the news "
            "into an ad. "
        )
        if tg:
            promo += f"Include this exact link once, unobtrusively: {tg}."
    return promo


def base_prompt(lang="ru"):
    """Базовая инструкция копирайтеру. lang: 'ru' или 'en'."""
    if lang == "en":
        lang_rules = (
            "Be human, not formal; you can break the fourth wall and address the "
            "reader as 'you'. Write everything in English."
        )
    else:
        lang_rules = (
            "Be human, not formal, you can break the fourth wall and refer to the "
            "reader as 'ты'. Write everything in Russian."
        )
    return (
        "Write a high-performing Threads-style post. Threads rewards takes over neutral "
        "info and heavily weights REPLIES in its algorithm, so the post must invite people "
        "to react, not just read.\n\n"
        "Line 1 (the hook) must stop the scroll on its own: open with a specific number, a "
        "bold contrarian claim, or a counter-intuitive observation — something strong enough "
        "that the reader either strongly agrees or gets outraged from the very first words. "
        "Never open with a neutral or generic statement.\n"
        "Take ONE clear, one-sided stance — do not stay balanced or purely informational. "
        "Touch a taboo topic, a common myth, or a painful truth people avoid saying out loud.\n"
        "Middle: one core idea only, no filler, concrete and specific (numbers, a real "
        "detail, a mini-case) rather than vague hype.\n"
        "End with a short line that invites replies: a direct question, an 'agree or "
        "disagree?' style prompt, or a call to share their own experience — not just a "
        "generic CTA.\n"
        + lang_rules + " "
        "Keep it tight, roughly 40-90 words, no more than 498 characters. Do not use emojis "
        "(only very rarely if truly on topic). Do not use '*' and do not wrap the text "
        "in quotes. Output ONLY the finished post text, nothing else.\n\nTopic:\n"
    )

# НОВОСТНЫЕ темы — про AI-тренды и что происходит в мире (охват).
NEWS_THEMES = [
    "News about neural networks and what's happening in the world of AI right now: "
    "a fresh trend, a breakthrough or a shift; what it means for business and ordinary "
    "people, who will win and who will be left behind.",
    "A sharp take on the latest AI trend and how fast automation is changing work and "
    "money; why most people are dangerously late to it.",
    "What the near future holds with AI: which jobs and routines will be automated first, "
    "and how businesses that adopt AI now will crush those that wait.",
]

# ТЕМЫ ПРО АВТОРА — личные истории/кейсы, которые продают услугу (заказать бота).
AUTHOR_THEMES = [
    "A first-person real story: how I built an AI bot that every day AUTOMATICALLY writes "
    "and publishes posts to Threads, Instagram and Telegram, fully on autopilot, with zero "
    "manual work. Tell it as a concrete, believable mini-case: what the routine was before, "
    "what changed, the result. Make business and account owners think 'I want the same'.",
    "A short, believable case story of automating a boring routine for a business or an "
    "account owner with a custom AI bot: the problem before, what the bot now does by itself, "
    "the time and money it saves. Specific and real, not hype.",
    "A personal story of how learning to build AI bots changed my life and income, and how I "
    "now set up these automations for clients who are tired of doing everything by hand. "
    "Honest and inspiring, so the reader wants to reach out and order one.",
]


def pick_theme(dt=None):
    """Выбирает тему и режим. Чередование по дню: чётный день года — новости,
    нечётный — история про автора. Возвращает (theme_text, is_author)."""
    if dt is None:
        dt = now_tz()
    if dt.timetuple().tm_yday % 2 == 0:
        return random.choice(NEWS_THEMES), False
    return random.choice(AUTHOR_THEMES), True

# AI-КАРТИНКИ ОТКЛЮЧЕНЫ 18.09.2026 — НЕ ВОЗВРАЩАТЬ.
# Раньше здесь генерировалась картинка через Pollinations.ai и уходила сразу в Threads,
# Instagram, LinkedIn и Telegram. Для мусульманских аккаунтов это оказалось неприемлемо:
# генератор регулярно рисовал женские фигуры (в ленту ушёл откровенный аниме-персонаж).
# Перепробовано и проверено вживую на реальных запусках:
#   — запрет людей в задании для нейросети, которая пишет промпт, — не спасает;
#   — приписка «no people, no faces» в самом промпте делает ХУЖЕ: диффузионная модель не
#     понимает отрицание и читает это как подсказку «people»;
#   — вычистка человеческих слов из промпта + safe-фильтр снижают брак, но не до нуля:
#     к слову «robot» модель дорисовывает гуманоида с женским телом.
# Гарантии «без людей» генератор дать не может, поэтому посты уходят текстом.
# Следствие: Instagram публиковаться не может (Feed требует фото) и пропускается,
# LinkedIn через webhook Make.com — тоже; прямой LinkedIn и Threads постят текстом.


# ------------------------------------------------------------------
#  Генерация текста (Groq, OpenAI-совместимый API)
# ------------------------------------------------------------------
def groq_chat(system, user):
    key = env("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY не задан в .env")
    model = env("GROQ_MODEL", "openai/gpt-oss-120b")
    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.9,
        },
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def generate_text(lang="ru", theme=None, is_author=None):
    """Генерирует текст поста. theme/is_author можно передать, чтобы русская и
    английская версии совпадали; иначе тема выбирается по дню (pick_theme)."""
    if theme is None:
        theme, is_author = pick_theme()
    if is_author is None:
        is_author = True
    topic = base_prompt(lang) + theme + author_block(is_author)
    text = groq_chat("You are a viral copywriter for social media.", topic)
    return text[:498]


# ------------------------------------------------------------------
#  Публикация: Threads
# ------------------------------------------------------------------
def post_threads(text, image_url):
    uid = env("THREADS_USER_ID")
    token = env("THREADS_ACCESS_TOKEN")
    base = f"https://graph.threads.net/v1.0/{uid}"

    params = {"access_token": token, "text": text}
    if image_url:
        params["media_type"] = "IMAGE"
        params["image_url"] = image_url
    else:
        params["media_type"] = "TEXT"

    r = requests.post(f"{base}/threads", params=params, timeout=60)
    if not r.ok and image_url:
        # Threads иногда не может скачать картинку с Pollinations (ошибка 2207052) —
        # тогда публикуем тот же пост без картинки, а не роняем весь запуск
        print("[threads] картинка отклонена, публикую текстом без неё")
        params = {"access_token": token, "text": text, "media_type": "TEXT"}
        r = requests.post(f"{base}/threads", params=params, timeout=60)
    r.raise_for_status()
    creation_id = r.json()["id"]

    # Threads рекомендует подождать перед публикацией контейнера
    time.sleep(10)
    r2 = requests.post(
        f"{base}/threads_publish",
        params={"access_token": token, "creation_id": creation_id},
        timeout=60,
    )
    r2.raise_for_status()
    return r2.json()


# ------------------------------------------------------------------
#  Публикация: Instagram (Graph API). Картинка ОБЯЗАТЕЛЬНА.
# ------------------------------------------------------------------
def post_instagram(text, image_url):
    if not image_url:
        # Instagram не умеет посты без изображения, а генерировать картинку больше нечем
        # (AI-картинки отключены). Раньше здесь была принудительная генерация.
        raise RuntimeError("Instagram Feed требует картинку, а AI-картинки отключены")

    uid = env("INSTAGRAM_USER_ID")
    token = env("INSTAGRAM_ACCESS_TOKEN")
    # Вход через Instagram (Instagram login) → адрес graph.instagram.com,
    # а НЕ graph.facebook.com (тот путь для входа через Facebook Page).
    base = f"https://graph.instagram.com/v21.0/{uid}"

    r = requests.post(
        f"{base}/media",
        params={"access_token": token, "image_url": image_url, "caption": text},
        timeout=60,
    )
    r.raise_for_status()
    creation_id = r.json()["id"]

    time.sleep(10)
    r2 = requests.post(
        f"{base}/media_publish",
        params={"access_token": token, "creation_id": creation_id},
        timeout=60,
    )
    r2.raise_for_status()
    return r2.json()


# ------------------------------------------------------------------
#  Публикация: LinkedIn (Posts API). Картинка заливается байтами.
# ------------------------------------------------------------------
def linkedin_escape(s):
    """В commentary LinkedIn спецсимволы нужно экранировать обратным слэшем."""
    for ch in "\\|{}@[]()<>#*_~":
        s = s.replace(ch, "\\" + ch)
    return s


def post_linkedin(text, image_url):
    token = env("LINKEDIN_ACCESS_TOKEN")
    author = env("LINKEDIN_AUTHOR_URN")  # пример: urn:li:person:XXXXXXXX
    version = env("LINKEDIN_VERSION", "202601")
    if not token or not author:
        raise RuntimeError("LINKEDIN_ACCESS_TOKEN / LINKEDIN_AUTHOR_URN не заданы")

    headers = {
        "Authorization": f"Bearer {token}",
        "X-Restli-Protocol-Version": "2.0.0",
        "LinkedIn-Version": version,
        "Content-Type": "application/json",
    }

    content = None
    if image_url:
        # 1. Регистрируем загрузку картинки
        init = requests.post(
            "https://api.linkedin.com/rest/images?action=initializeUpload",
            headers=headers,
            json={"initializeUploadRequest": {"owner": author}},
            timeout=60,
        )
        init.raise_for_status()
        value = init.json()["value"]
        upload_url = value["uploadUrl"]
        image_urn = value["image"]

        # 2. Скачиваем картинку с Pollinations и заливаем байтами в LinkedIn
        img = requests.get(image_url, timeout=120)
        img.raise_for_status()
        up = requests.put(
            upload_url,
            data=img.content,
            headers={"Authorization": f"Bearer {token}"},
            timeout=120,
        )
        up.raise_for_status()
        content = {"media": {"title": "post", "id": image_urn}}

    body = {
        "author": author,
        "commentary": linkedin_escape(text),
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    if content:
        body["content"] = content

    r = requests.post(
        "https://api.linkedin.com/rest/posts", headers=headers, json=body, timeout=60
    )
    r.raise_for_status()
    return {"id": r.headers.get("x-restli-id", "ok")}


# ------------------------------------------------------------------
#  Публикация: LinkedIn через Zapier-вебхук (обход без Developer App/Page)
# ------------------------------------------------------------------
def post_linkedin_webhook(text, image_url):
    url = env("LINKEDIN_WEBHOOK_URL")
    if not url:
        raise RuntimeError("LINKEDIN_WEBHOOK_URL не задан в .env")
    r = requests.post(
        url,
        params={"text": text, "image_url": image_url or ""},
        timeout=60,
    )
    r.raise_for_status()
    return {"status": "sent to zapier"}


# ------------------------------------------------------------------
#  Telegram
# ------------------------------------------------------------------
def telegram_send(text, image_url=None):
    if not env_bool("TELEGRAM_ENABLED"):
        return
    token = env("TELEGRAM_BOT_TOKEN")
    chat = env("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return
    base = f"https://api.telegram.org/bot{token}"
    try:
        if image_url:
            requests.post(
                f"{base}/sendPhoto",
                data={"chat_id": chat, "photo": image_url, "caption": text[:1024]},
                timeout=60,
            )
        else:
            requests.post(
                f"{base}/sendMessage",
                data={"chat_id": chat, "text": text},
                timeout=60,
            )
    except requests.RequestException as e:
        print(f"[telegram] не отправилось: {e}")


def notify_owner(text):
    alert_bot_token = env("ALERT_BOT_TOKEN")
    alert_chat_id = env("ALERT_CHAT_ID")
    if not alert_bot_token or not alert_chat_id:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{alert_bot_token}/sendMessage",
            json={"chat_id": alert_chat_id, "text": text},
            timeout=15,
        )
    except requests.RequestException:
        pass


def describe_http_error(e):
    """Понятный текст ошибки HTTP без секретов (токен в URL не должен уходить в Telegram)."""
    resp = e.response
    body = resp.text if resp is not None else ""
    code = resp.status_code if resp is not None else "?"
    msg = ""
    try:
        err = json.loads(body).get("error", {})
        msg = err.get("message", "")
        if err.get("code") == 190 and "threads.com" in msg:
            return (f"{code}: Threads заблокировал доступ, пока не войдёшь в аккаунт. "
                    "Зайди на threads.com (или в приложение Threads) под аккаунтом бота "
                    "и выполни то, что попросит (подтвердить вход/принять условия). "
                    "Если после этого ошибка повторится — нужен новый токен (get_threads_token.py).")
        if err.get("code") == 190:
            return f"{code}: токен недействителен — нужен новый токен. ({msg})"
    except (ValueError, AttributeError):
        pass
    return f"{code}: {msg or body[:300]}"


def redact(text):
    """Вырезает токены из любого текста ошибки."""
    text = re.sub(r"(access_token=)[^&\s]+", r"\1***", str(text))
    return re.sub(r"(bot)\d+:[\w-]+", r"\1***", text)


def notify_failure(reason):
    reason = redact(reason)
    print(f"[СБОЙ] {reason}")
    telegram_send(f"СБОЙ, ПРОВЕРЬ ЧЕ ТАМ: {reason}")
    notify_owner(f"⚠️ Бот «Threads/Instagram автопостинг» упал с ошибкой.\nОшибка: {reason}")


# ------------------------------------------------------------------
#  Ночная пауза
# ------------------------------------------------------------------
def parse_hhmm(s):
    h, m = s.split(":")
    return dtime(int(h), int(m))


def is_night(now):
    start = parse_hhmm(env("NIGHT_START", "23:39"))
    end = parse_hhmm(env("NIGHT_END", "04:59"))
    t = now.time()
    if start <= end:
        return start <= t <= end
    # интервал переходит через полночь
    return t >= start or t <= end


def now_tz():
    tzname = env("TIMEZONE", "Europe/Moscow")
    if ZoneInfo:
        try:
            return datetime.now(ZoneInfo(tzname))
        except Exception:
            pass
    return datetime.now()


# ------------------------------------------------------------------
#  Один цикл публикации
# ------------------------------------------------------------------
def run_once():
    # Одна тема на весь цикл: чередуем по дню (новости / история про автора),
    # чтобы русская и английская версии совпадали по смыслу.
    theme, is_author = pick_theme()
    print(f"[тема] {'ПРО АВТОРА (история/кейс)' if is_author else 'НОВОСТИ'}")

    # Русский текст — для Threads и Telegram.
    text_ru = generate_text("ru", theme, is_author)
    print(f"\n--- Текст поста (RU) ---\n{text_ru}\n-------------------")

    # Английский текст — только если включён Instagram или LinkedIn (экономим запросы).
    linkedin_on = env_bool("LINKEDIN_ENABLED") or bool(env("LINKEDIN_WEBHOOK_URL"))
    need_en = env_bool("INSTAGRAM_ENABLED") or linkedin_on
    text_en = None
    if need_en:
        text_en = generate_text("en", theme, is_author)
        print(f"\n--- Post text (EN) ---\n{text_en}\n-------------------")

    # Картинок нет вообще: AI-генерация отключена (см. комментарий в начале файла),
    # а других источников изображения у этого бота нет. Все посты уходят текстом.
    image_url = None

    posted_anywhere = False
    errors = []

    # Каждая соцсеть в своём try — падение одной не мешает остальным
    # и не отменяет дубль в Telegram. В конце, если были ошибки, роняем
    # запуск целиком, чтобы пришёл алерт и GitHub Actions пометил сбой.
    def _try(name, fn):
        nonlocal posted_anywhere
        try:
            fn()
            print(f"[{name}] опубликовано")
            posted_anywhere = True
        except requests.HTTPError as e:
            errors.append(f"{name}: {describe_http_error(e)}")
            print(f"[{name}] СБОЙ: {redact(e)} | {describe_http_error(e)}")
        except Exception as e:
            errors.append(f"{name}: {e}")
            print(f"[{name}] СБОЙ: {e}")

    if env_bool("THREADS_ENABLED"):
        _try("threads", lambda: post_threads(text_ru, image_url))

    # Instagram Feed и сценарий «Create an Image Post» в Make.com без картинки работать
    # не умеют, а картинок у бота больше нет. Это не сбой, а осознанное решение, поэтому
    # просто пропускаем их с понятным сообщением — без алерта и без падения запуска.
    if env_bool("INSTAGRAM_ENABLED"):
        print("[instagram] пропущен: Feed не принимает пост без фото, а AI-картинки отключены")

    if env("LINKEDIN_WEBHOOK_URL") and env_bool("LINKEDIN_WEBHOOK_TEXT_ONLY"):
        # Сценарий Make.com переделан на текстовый пост (Create a Text Post) — фото не нужно.
        _try("linkedin", lambda: post_linkedin_webhook(text_en, None))
    elif env("LINKEDIN_WEBHOOK_URL"):
        print("[linkedin] webhook пропущен: сценарий Make.com требует фото, а AI-картинки отключены")
    elif env_bool("LINKEDIN_ENABLED"):
        # Прямой LinkedIn умеет и текстовый пост — он продолжает работать.
        _try("linkedin", lambda: post_linkedin(text_en, image_url))

    if not posted_anywhere:
        print("[!] Ни одна соцсеть не включена в .env")

    # Дубль в Telegram (русская версия) — делаем всегда, даже если соцсети упали
    telegram_send(text_ru, image_url)

    if errors:
        raise RuntimeError("; ".join(errors))


# ------------------------------------------------------------------
#  Главный цикл
# ------------------------------------------------------------------
def main():
    print("social-autopost запущен. Ctrl+C для остановки.")
    imin = env_int("INTERVAL_MIN", 29)
    imax = env_int("INTERVAL_MAX", 70)

    while True:
        now = now_tz()
        if is_night(now):
            print(f"[{now:%H:%M}] Ночь — спим 1 мин и проверяем снова.")
            time.sleep(60)
            continue

        try:
            run_once()
        except requests.HTTPError as e:
            notify_failure(describe_http_error(e))
        except Exception as e:
            notify_failure(str(e))

        wait_min = random.randint(imin, imax)
        print(f"Следующий пост через {wait_min} мин.")
        time.sleep(wait_min * 60)


def main_once():
    """Один пост и выход. Используется автопилотом (GitHub Actions по расписанию)."""
    print("social-autopost: разовый запуск (--once).")
    try:
        run_once()
    except requests.HTTPError as e:
        notify_failure(describe_http_error(e))
        sys.exit(1)
    except Exception as e:
        notify_failure(str(e))
        sys.exit(1)


if __name__ == "__main__":
    try:
        if "--once" in sys.argv:
            main_once()
        else:
            main()
    except KeyboardInterrupt:
        print("\nОстановлено.")
        sys.exit(0)
