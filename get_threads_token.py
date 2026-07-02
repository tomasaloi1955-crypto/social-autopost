"""
Помощник для получения токена Threads.

Запуск:  python get_threads_token.py

Что делает:
1. Читает THREADS_APP_ID, THREADS_APP_SECRET, THREADS_REDIRECT_URI из .env
2. Печатает ссылку авторизации — открой её, войди в нужный Threads, нажми «Разрешить»
3. Тебя перекинет на https://localhost/?code=...  (страница не загрузится — это нормально)
4. Скопируй ВЕСЬ адрес из адресной строки и вставь сюда
5. Скрипт сам обменяет его на долгоживущий токен (~60 дней),
   узнает твой Threads User ID и впишет оба значения в .env
"""

import re
import sys
import urllib.parse
from pathlib import Path

import requests

ENV_PATH = Path(__file__).with_name(".env")
SCOPE = "threads_basic,threads_content_publish"


def read_env():
    data = {}
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip()
    return data


def set_env(key, value):
    """Заменить или добавить строку KEY=value в .env, сохранив остальное."""
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    found = False
    for i, line in enumerate(lines):
        if re.match(rf"\s*{re.escape(key)}\s*=", line):
            lines[i] = f"{key}={value}"
            found = True
            break
    if not found:
        lines.append(f"{key}={value}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    env = read_env()
    app_id = env.get("THREADS_APP_ID", "")
    app_secret = env.get("THREADS_APP_SECRET", "")
    redirect = env.get("THREADS_REDIRECT_URI", "https://localhost/")

    if not app_id or not app_secret:
        print("❌ В .env не заполнены THREADS_APP_ID и/или THREADS_APP_SECRET.")
        print("   Открой файл .env и впиши их (секрет — кнопка «Показать» в настройках Threads).")
        sys.exit(1)

    # 1. Ссылка авторизации
    auth_url = (
        "https://threads.net/oauth/authorize?"
        + urllib.parse.urlencode(
            {
                "client_id": app_id,
                "redirect_uri": redirect,
                "scope": SCOPE,
                "response_type": "code",
            }
        )
    )
    print("\n" + "=" * 70)
    print("ШАГ 1. Открой эту ссылку в браузере (скопируй целиком):\n")
    print(auth_url)
    print("\nВойди в нужный аккаунт Threads и нажми «Разрешить».")
    print("Тебя перекинет на адрес вида  https://localhost/?code=XXXXX")
    print("Страница не откроется — это НОРМАЛЬНО. Скопируй весь адрес сверху.")
    print("=" * 70)

    pasted = input("\nШАГ 2. Вставь сюда адрес (или только code) и нажми Enter:\n> ").strip()

    # достаём code
    m = re.search(r"code=([^&#]+)", pasted)
    code = m.group(1) if m else pasted
    code = code.replace("#_", "").strip()
    if not code:
        print("❌ Не нашёл code. Попробуй ещё раз.")
        sys.exit(1)

    # 2. code -> короткий токен
    print("\n⏳ Меняю код на токен...")
    r = requests.post(
        "https://graph.threads.net/oauth/access_token",
        data={
            "client_id": app_id,
            "client_secret": app_secret,
            "grant_type": "authorization_code",
            "redirect_uri": redirect,
            "code": code,
        },
        timeout=30,
    )
    if r.status_code != 200:
        print("❌ Ошибка при обмене кода:", r.text)
        sys.exit(1)
    short = r.json()
    short_token = short["access_token"]
    user_id = str(short.get("user_id", ""))

    # 3. короткий -> долгий токен (~60 дней)
    print("⏳ Делаю токен долгоживущим (~60 дней)...")
    r = requests.get(
        "https://graph.threads.net/access_token",
        params={
            "grant_type": "th_exchange_token",
            "client_secret": app_secret,
            "access_token": short_token,
        },
        timeout=30,
    )
    if r.status_code != 200:
        print("❌ Ошибка при продлении токена:", r.text)
        sys.exit(1)
    long_token = r.json()["access_token"]

    # 4. узнаём user id (если не пришёл)
    if not user_id:
        r = requests.get(
            "https://graph.threads.net/v1.0/me",
            params={"fields": "id,username", "access_token": long_token},
            timeout=30,
        )
        if r.status_code == 200:
            user_id = str(r.json().get("id", ""))

    # 5. пишем в .env
    set_env("THREADS_USER_ID", user_id)
    set_env("THREADS_ACCESS_TOKEN", long_token)

    print("\n" + "=" * 70)
    print("✅ ГОТОВО! В .env записаны:")
    print(f"   THREADS_USER_ID = {user_id}")
    print(f"   THREADS_ACCESS_TOKEN = {long_token[:12]}…(скрыто)")
    print("=" * 70)
    print("Можешь сказать Claude «токен готов» — он запустит тест.")


if __name__ == "__main__":
    main()
