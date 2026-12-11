import json
import os
from typing import Optional

import asyncpg
import redis.asyncio as aioredis
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ["REDIS_URL"]

CACHE_TTL = 60  # секунд, ФТ 3.8 «ограниченное время»

app = FastAPI(title="search-service", root_path="/api/search")

pool: asyncpg.Pool | None = None
redis: aioredis.Redis | None = None


@app.on_event("startup")
async def startup():
    global pool, redis
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
    redis = aioredis.from_url(REDIS_URL, decode_responses=True)


@app.on_event("shutdown")
async def shutdown():
    if pool:
        await pool.close()
    if redis:
        await redis.close()


def ok(data=None):
    return {"status": "success", "data": data, "error": None, "content": None}


def err(code: int, error: str, content: str | None = None):
    return JSONResponse(
        status_code=code,
        content={"status": "error", "data": None, "error": error, "content": content},
    )


@app.exception_handler(HTTPException)
async def http_exc_handler(request: Request, exc: HTTPException):
    return err(exc.status_code, exc.detail)


@app.get("/health")
async def health():
    return ok({"service": "search"})


@app.get("/search")
async def search(
    q: str = Query(..., min_length=1, description="поисковый запрос"),
    type: str = Query("track", pattern="^(artist|track|lyrics)$"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    # ФТ 3.7 — пустой запрос
    if not q or not q.strip():
        raise HTTPException(400, "query is empty")

    q = q.strip()
    # ФТ 3.8 — кэш в Redis (ключ по ТЗ 7.3: search:<тип>:<запрос>)
    revision = await redis.get("search:revision") or "0"
    cache_key = f"search:results:{revision}:{type}:{q.lower()}:{page}:{limit}"
    cached = await redis.get(cache_key)
    if cached:
        return ok(json.loads(cached))

    offset = (page - 1) * limit

    async with pool.acquire() as conn:
        if type == "artist":
            # ФТ 3.1 — поиск по имени исполнителя
            rows = await conn.fetch(
                """SELECT id, name, description, image_url
                   FROM artists
                   WHERE name ILIKE $1
                   ORDER BY name
                   LIMIT $2 OFFSET $3""",
                f"%{q}%", limit, offset,
            )
            total = await conn.fetchval(
                "SELECT COUNT(*) FROM artists WHERE name ILIKE $1", f"%{q}%"
            )
            results = [dict(r) for r in rows]

        elif type == "track":
            # ФТ 3.2 — поиск по названию трека
            # ФТ 3.5 — релевантность: точное совпадение title > частичное
            rows = await conn.fetch(
                """SELECT t.id, t.title, t.duration_sec, t.lyrics,
                          ar.id AS artist_id, ar.name AS artist_name,
                          al.id AS album_id, al.title AS album_title
                   FROM tracks t
                   JOIN artists ar ON ar.id = t.artist_id
                   LEFT JOIN albums al ON al.id = t.album_id
                   WHERE t.title ILIKE $1
                   ORDER BY
                     CASE WHEN LOWER(t.title) = LOWER($2) THEN 0
                          WHEN LOWER(t.title) LIKE LOWER($2) || '%' THEN 1
                          ELSE 2 END,
                     t.title
                   LIMIT $3 OFFSET $4""",
                f"%{q}%", q, limit, offset,
            )
            total = await conn.fetchval(
                "SELECT COUNT(*) FROM tracks WHERE title ILIKE $1", f"%{q}%"
            )
            results = [dict(r) for r in rows]

        else:  # lyrics
            # ФТ 3.3 — поиск по фрагменту текста
            rows = await conn.fetch(
                """SELECT t.id, t.title, t.duration_sec, t.lyrics,
                          ar.id AS artist_id, ar.name AS artist_name,
                          al.id AS album_id, al.title AS album_title
                   FROM tracks t
                   JOIN artists ar ON ar.id = t.artist_id
                   LEFT JOIN albums al ON al.id = t.album_id
                   WHERE t.lyrics ILIKE $1
                   ORDER BY t.title
                   LIMIT $2 OFFSET $3""",
                f"%{q}%", limit, offset,
            )
            total = await conn.fetchval(
                "SELECT COUNT(*) FROM tracks WHERE lyrics ILIKE $1", f"%{q}%"
            )
            results = [dict(r) for r in rows]

    # ФТ 3.6 — постраничная выдача
    data = {
        "query": q,
        "type": type,
        "page": page,
        "limit": limit,
        "total": total,
        "results": results,
    }
    # ФТ 3.8 — кэшируем на 60 сек
    await redis.set(cache_key, json.dumps(data, default=str), ex=CACHE_TTL)
    return ok(data)
