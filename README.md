# Music Service

Музыкальный стриминговый веб-сервис, построенный как набор независимых микросервисов.
Проект выполнен в рамках учебного курса по backend-разработке.

## О проекте

Сервис позволяет слушать и скачивать музыку, искать композиции и исполнителей,
просматривать дискографию артистов и загружать собственные треки.
Зарегистрированные пользователи могут собирать плейлисты и сохранять
понравившиеся композиции в личную библиотеку.

**Основная цель проекта** — отработать на практике построение распределённой системы:
разделение ответственности между сервисами, изолированное хранение данных,
кэширование и запуск всего окружения одной командой.

## Возможности

- Регистрация и авторизация пользователей (JWT, access + refresh)
- Потоковое воспроизведение треков с возможностью перемотки (HTTP Range)
- Скачивание композиций
- Поиск по имени исполнителя, названию трека и тексту песни
- Просмотр исполнителей, их альбомов и треклистов
- Загрузка собственных треков (mp3, flac, wav, ≤ 50 МБ)
- Плейлисты и личная библиотека
- Тёмная тема, адаптивный плеер

## Архитектура

Серверная часть разделена на **четыре микросервиса**. У каждого сервиса
**собственная база данных** PostgreSQL, обмен данными между сервисами идёт по HTTP.
Все запросы клиента проходят через единый шлюз **nginx**, который направляет их
в нужный сервис.

| Сервис | Язык | Назначение |
|---|---|---|
| **auth-service** | Python (FastAPI) | Регистрация, вход, JWT, профиль |
| **catalog-service** | Python (FastAPI) | Исполнители, альбомы, треки, плейлисты, библиотека |
| **search-service** | Python (FastAPI) | Полнотекстовый поиск (artist/track/lyrics) + Redis-кэш |
| **streaming-service** | Go | Загрузка файлов, потоковая отдача (Range), скачивание, счётчик прослушиваний |

**Инфраструктура:**
- **PostgreSQL** — 3 базы (`auth_db`, `catalog_db`, `streaming_db`)
- **Redis** — кэш поиска, refresh-токены, счётчики прослушиваний
- **nginx** — шлюз + раздача статики (фронт)
- **Docker volume** `audio_data` — аудиофайлы (в БД только метаданные)

### Маршрутизация через шлюз

| Префикс | Куда |
|---|---|
| `/api/auth/*` | auth-service |
| `/api/catalog/*` | catalog-service |
| `/api/search/*` | search-service |
| `/api/stream/*` | streaming-service |
| `/` | статические файлы фронта |

## Технологии

| Область | Используется |
|---|---|
| Бэкенд | Python 3.12 (FastAPI), Go 1.22 |
| БД | PostgreSQL 16 |
| Кэш | Redis 7 |
| Шлюз | nginx 1.27 |
| Фронт | HTML, CSS, чистый JavaScript (без сборки) |
| Развёртывание | Docker, docker-compose |

## Структура репозитория

```text
├── auth-service/          # регистрация, вход, JWT
├── catalog-service/       # каталог, плейлисты, библиотека
├── search-service/        # поиск + Redis-кэш
├── streaming-service/     # загрузка/стриминг/скачивание (Go)
├── frontend/              # SPA (index.html, app.js, style.css)
├── gateway/               # nginx.conf
├── init-db/               # init.sql (схемы 3 БД)
├── seed/                  # seed.sql, seed_streaming.sql, generate.ps1
├── docker-compose.yml
├── .env.example
└── README.md
```

## Требования

- **Docker Desktop** (Docker Engine + Docker Compose)
- Свободные порты: **8080** (основной), 5432, 6379 (внутренние)
- ~2 ГБ свободной RAM для контейнеров
- **PowerShell** (Windows) или **bash** (Linux/macOS)
- **Python 3.10+** — *только* для генерации seed-аудио (опционально, можно PowerShell)

## Быстрый старт

### 1. Клонировать репозиторий

```bash
git clone https://github.com/SAFE9HOUSE/Music_service.git
cd Music_service
```

### 2. Создать .env

#### Windows (PowerShell)

```powershell
copy .env.example .env
```

#### Linux/macOS

```bash
cp .env.example .env
```

Открой .env и проверь значения по умолчанию для локального запуска 

```env
POSTGRES_USER=music
POSTGRES_PASSWORD=music_password
JWT_SECRET=change_me_to_long_random_string_at_least_32_chars
```

### 3. Собрать и запустить

```bash
docker compose up -d --build
```

### 4. Проверить, что все поднялось

```bash
docker compose ps
```

Должны быть 7 контейнеров:

```text
music-postgres — Up (healthy)
music-redis — Up (healthy)
music-auth, music-catalog, music-search, music-streaming — Up
music-gateway — Up (порт 8080)
```

### 5. Что открывать в браузере 


- **Фронт:** http://localhost:8080
- **Swagger auth:** http://localhost:8080/api/auth/docs
- **Swagger catalog:** http://localhost:8080/api/catalog/docs
- **Swagger search:** http://localhost:8080/api/search/docs
- **streaming-service (Go)** не имеет Swagger — проверяется через curl/Postman


## Seed-данные (5 демо-треков)

Чтобы в каталоге были треки без ручной загрузки, есть генератор WAV

### 1. Сгенерировать WAV

```powershell
.\seed\generate.ps1
```

В папке seed/ появятся 5 файлов: neon.wav, afterglow.wav, midnight.wav,
glass.wav, orbit.wav.

### 2. Скопировать WAV в контейнер

```bash
docker cp seed/. music-streaming:/data/audio/seed/
```

#### Проверка: 

```bash
docker exec music-streaming ls -la /data/audio/seed/
```

Должно быть 5 .wav.

### 3. Загрузить метаданные (catalog_db)

```bash
docker exec -i music-postgres psql -U postgres -d catalog_db < seed/seed.sql
```

### 4. Загрузить track_files (streaming_db)

```bash
docker exec -i music-postgres psql -U postgres -d streaming_db < seed/seed_streaming.sql
```

### 5. Проверить, что seed играет

```bash
curl -I http://localhost:8080/api/stream/tracks/1/stream
```

## Управление окружением

| Действие | Команда |
|---|---|
| Запуск в фоне | `docker compose up -d` |
| Запуск + пересборка | `docker compose up -d --build` |
| Пересобрать **один** сервис | `docker compose up -d --build auth-service` |
| Логи сервиса | `docker compose logs -f auth-service` |
| Остановка (данные целы) | `docker compose down` |
| Остановка + **стереть БД** | `docker compose down -v` |
| Что запущено | `docker compose ps` |

### Когда нужен `--build`

- Поменял код (`main.py`, `main.go`) → `--build`
- Поменял `requirements.txt` / `go.mod` → `--build`
- Поменял `nginx.conf` → `docker compose restart gateway`
- Поменял `.env` → `docker compose down && docker compose up -d`
- Просто перезапуск → без `--build`

### Когда нужен `down -v`

Только для **сброса БД** (пересоздать таблицы). **Данные пропадут.**

## Пользовательские сценарии

При локальном запуске через Docker Compose на `http://localhost:8080` автоматически
создаются два демо-аккаунта:

| Логин | Пароль | Возможности |
|---|---|---|
| `admin` | `admin` | Управление треками и аккаунтами в разделе «Пользователи» |
| `manager` | `manager` | Загрузка треков, редактирование и удаление через окно трека |

Новые регистрации получают роль `user`: поиск, прослушивание, скачивание,
библиотека и плейлисты. При обновлении существующей базы роли добавляются
автоматически. Демо-аккаунты создаются один раз: перезапуск не сбрасывает их
пароли и не восстанавливает удалённый аккаунт. `ENABLE_DEMO_ACCOUNTS=0` в `.env`
отключает их создание; уже созданные аккаунты остаются.

1. **Слушатель.** Регистрируется → ищет исполнителя → открывает альбом → запускает трек.
2. **Поиск по тексту.** Вводит фрагмент песни → получает треки, где он встречается.
3. **Менеджер или администратор.** Загружает трек (mp3/flac/wav, ≤50 МБ, подтверждает права) →
   трек появляется в каталоге, доступен для поиска.
4. **Коллекционер.** Добавляет треки в библиотеку → группирует в плейлисты.
