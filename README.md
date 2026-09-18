# social-autopost

Бесплатный аналог n8n-сценария «Автоматизация в Threads!».
Генерирует посты ИИ и сам публикует их в **Threads**, **Instagram** и **LinkedIn**,
дублирует в **Telegram**. Без n8n и без платных подписок.

Во всех постах ты подаёшься как **автоматизатор нейросетей**, а в текст органично
вшивается ссылка на твой личный Telegram (настраивается в `.env`).

## Что платно, а что нет

| Часть | Сервис | Цена |
|------|--------|------|
| Текст | **Groq** (Llama) | **бесплатно**, карта не нужна — 14 400 запросов/день |
| Картинки | ~~Pollinations.ai~~ — **отключены 18.09.2026** | посты текстовые |
| Threads | Meta Graph API | бесплатно |
| Instagram | Meta Graph API | бесплатно |
| LinkedIn | LinkedIn Posts API | бесплатно |
| Telegram | Bot API | бесплатно |

Постинг каждые 29–70 минут = ~20–30 постов в день. Лимитов Groq хватает с огромным запасом.

## Установка

```bash
cd C:\Users\lima2\social-autopost
pip install -r requirements.txt
copy .env.example .env      # потом открой .env и заполни ключи
python main.py
```

## Где взять ключи

### 1. Groq (текст) — обязательно
- Зайди на https://console.groq.com → войди → **API Keys** → создай ключ.
- Вставь в `.env` → `GROQ_API_KEY=...`

### 2. Threads
- Нужен аккаунт Threads + приложение в https://developers.facebook.com
- Подключи продукт **Threads API**, получи `THREADS_USER_ID` и долгоживущий `THREADS_ACCESS_TOKEN`.

### 3. Instagram (опционально)
- Нужен **бизнес/креатор** аккаунт Instagram, привязанный к Facebook-странице.
- В приложении Facebook подключи **Instagram Graph API**, получи `INSTAGRAM_USER_ID` и токен.
- ⚠️ Instagram **не умеет** посты без картинки — скрипт сам сгенерирует картинку, если её нет.
- Включи: `INSTAGRAM_ENABLED=true`

### 4. LinkedIn (опционально)
- Создай приложение на https://www.linkedin.com/developers/apps
- Подключи продукт **Share on LinkedIn** (и **Sign In with LinkedIn using OpenID Connect**).
- Через OAuth 2.0 получи access token со scope **`w_member_social`** (для постинга)
  и `profile`/`openid` (чтобы узнать свой ID).
- Узнай свой URN: запрос `GET https://api.linkedin.com/v2/userinfo` вернёт поле `sub` —
  твой URN будет `urn:li:person:<sub>`. Впиши в `LINKEDIN_AUTHOR_URN`.
- Вставь токен в `LINKEDIN_ACCESS_TOKEN`, поставь `LINKEDIN_ENABLED=true`.
- ⚠️ Токен живёт ~60 дней — потом надо обновлять.
- ⚠️ Если API вернёт ошибку версии — поменяй `LINKEDIN_VERSION` на актуальный месяц (ГГГГММ).

### 5. Telegram
- Создай бота у **@BotFather** → получишь `TELEGRAM_BOT_TOKEN`.
- Свой `TELEGRAM_CHAT_ID` узнай у **@userinfobot**.
- Бота нужно один раз написать самому (или добавить в канал админом).

## Реклама себя (самопиар)
В `.env` есть два поля — они вшиваются во все посты:
- `AUTHOR_ROLE` — как тебя подавать (по умолчанию: «эксперт по автоматизации
  бизнеса и рутины с помощью нейросетей»).
- `AUTHOR_TELEGRAM` — ссылка/юзернейм твоего **личного** ТГ (напр. `@my_channel`
  или `https://t.me/my_channel`). ИИ органично вставит её в текст один раз,
  без навязчивой рекламы.

Если `AUTHOR_TELEGRAM` оставить пустым — ИИ будет ссылаться на «канал в шапке профиля».

## Настройки расписания (в .env)
- `INTERVAL_MIN` / `INTERVAL_MAX` — пауза между постами в минутах (29–70).
- Картинок нет: AI-генерация отключена 18.09.2026, настройка `IMAGE_PROBABILITY` удалена.
- `NIGHT_START` / `NIGHT_END` + `TIMEZONE` — ночная пауза.

## Чтобы не держать комп включённым 24/7
Скрипт (как и self-hosted n8n) должен где-то постоянно работать. Варианты:
- **Дешёвый VPS** (~3–5 $/мес): Oracle Cloud Free Tier — вообще бесплатно навсегда.
- Запустить на VPS: `nohup python main.py &` или через `systemd` / `screen`.
- Можно и на своём ПК, но тогда комп должен быть включён и не уходить в сон.

## Остановка
`Ctrl + C` в окне терминала.
