import logging
import os
from typing import Optional

import asyncpg
import httpx
import redis.asyncio as aioredis
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ["REDIS_URL"]
AUTH_URL = os.getenv("AUTH_URL", "http://auth-service:8001")

bearer = HTTPBearer(auto_error=False)

app = FastAPI(title="catalog-service", root_path="/api/catalog")

pool: asyncpg.Pool | None = None
redis: aioredis.Redis | None = None
auth: httpx.AsyncClient | None = None


@app.on_event("startup")
async def startup():
    global pool, redis, auth
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
    redis = aioredis.from_url(REDIS_URL, decode_responses=True)
    auth = httpx.AsyncClient(base_url=AUTH_URL, timeout=5)


@app.on_event("shutdown")
async def shutdown():
    if pool:
        await pool.close()
    if redis:
        await redis.close()
    if auth:
        await auth.aclose()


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


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> dict:
    if creds is None:
        raise HTTPException(401, "unauthorized")
    try:
        response = await auth.get("/me", headers={"Authorization": f"Bearer {creds.credentials}"})
    except httpx.RequestError:
        raise HTTPException(503, "auth-service unavailable")
    if response.status_code == 401:
        raise HTTPException(401, "invalid session")
    if response.status_code != 200:
        raise HTTPException(503, "auth-service unavailable")
    return response.json()["data"]


def require_track_manager(user: dict = Depends(get_current_user)):
    if user["role"] not in ("admin", "manager"):
        raise HTTPException(403, "Требуется роль менеджера или администратора")
    return user


async def invalidate_search():
    try:
        await redis.incr("search:revision")
    except RedisError:
        logging.exception("Could not invalidate search cache")


# ---------- Схемы ----------
class TrackIn(BaseModel):
    artist_id: Optional[int] = None
    artist_name: Optional[str] = None
    album_id: Optional[int] = None
    album_title: Optional[str] = None
    title: str = Field(min_length=1, max_length=255)
    duration_sec: Optional[int] = None
    lyrics: Optional[str] = None
    file_path: Optional[str] = None


class TrackUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    artist_name: str = Field(min_length=1, max_length=255)
    lyrics: str | None = None


class PlaylistIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)


class PlaylistTrackIn(BaseModel):
    track_id: int


# ---------- Health ----------
@app.get("/health")
async def health():
    return ok({"service": "catalog"})


# ---------- Артисты / альбомы / треки ----------
@app.get("/artists/{artist_id}")
async def get_artist(artist_id: int):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, name, description, image_url FROM artists WHERE id=$1",
            artist_id,
        )
    if not row:
        raise HTTPException(404, "artist not found")
    return ok(dict(row))


@app.get("/artists/{artist_id}/albums")
async def get_artist_albums(artist_id: int):
    async with pool.acquire() as conn:
        exists = await conn.fetchval("SELECT 1 FROM artists WHERE id=$1", artist_id)
        if not exists:
            raise HTTPException(404, "artist not found")
        rows = await conn.fetch(
            """SELECT a.id, a.title, a.release_year, a.cover_url,
                      (SELECT COUNT(*) FROM tracks t WHERE t.album_id = a.id) AS tracks_count
               FROM albums a WHERE a.artist_id=$1 ORDER BY a.release_year""",
            artist_id,
        )
    return ok([dict(r) for r in rows])


@app.get("/albums/{album_id}")
async def get_album(album_id: int):
    async with pool.acquire() as conn:
        album = await conn.fetchrow(
            "SELECT id, artist_id, title, release_year, cover_url FROM albums WHERE id=$1",
            album_id,
        )
        if not album:
            raise HTTPException(404, "album not found")
        tracks = await conn.fetch(
            """SELECT id, title, duration_sec FROM tracks
               WHERE album_id=$1 ORDER BY id""",
            album_id,
        )
    data = dict(album)
    data["tracks"] = [dict(t) for t in tracks]
    return ok(data)


@app.get("/tracks/{track_id}")
async def get_track(track_id: int):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT t.id, t.title, t.duration_sec, t.lyrics, t.file_path,
                      t.artist_id, ar.name AS artist_name,
                      t.album_id, al.title AS album_title
               FROM tracks t
               JOIN artists ar ON ar.id = t.artist_id
               LEFT JOIN albums al ON al.id = t.album_id
               WHERE t.id=$1""",
            track_id,
        )
    if not row:
        raise HTTPException(404, "track not found")
    return ok(dict(row))


@app.post("/internal/tracks")
async def create_track(body: TrackIn, user: dict = Depends(require_track_manager)):
    async with pool.acquire() as conn:
        artist_id = body.artist_id
        if not artist_id:
            if not body.artist_name:
                raise HTTPException(400, "artist_id or artist_name required")
            # найти или создать исполнителя по имени
            row = await conn.fetchrow(
                "SELECT id FROM artists WHERE name=$1", body.artist_name
            )
            if row:
                artist_id = row["id"]
            else:
                artist_id = await conn.fetchval(
                    "INSERT INTO artists (name) VALUES ($1) RETURNING id",
                    body.artist_name,
                )

        album_id = body.album_id
        if not album_id and body.album_title:
            row = await conn.fetchrow(
                "SELECT id FROM albums WHERE artist_id=$1 AND title=$2",
                artist_id, body.album_title,
            )
            if row:
                album_id = row["id"]
            else:
                album_id = await conn.fetchval(
                    "INSERT INTO albums (artist_id, title) VALUES ($1,$2) RETURNING id",
                    artist_id, body.album_title,
                )

        row = await conn.fetchrow(
            """INSERT INTO tracks
               (artist_id, album_id, title, duration_sec, lyrics, file_path, uploaded_by)
               VALUES ($1,$2,$3,$4,$5,$6,$7)
               RETURNING id, title, artist_id, album_id""",
            artist_id, album_id, body.title,
            body.duration_sec, body.lyrics, body.file_path, user["id"],
        )
    await invalidate_search()
    return ok(dict(row))


@app.put("/tracks/{track_id}")
async def update_track(track_id: int, body: TrackUpdate, _user: dict = Depends(require_track_manager)):
    title, artist_name = body.title.strip(), body.artist_name.strip()
    if not title or not artist_name:
        raise HTTPException(400, "Укажи название и исполнителя")
    async with pool.acquire() as conn, conn.transaction():
        existing = await conn.fetchrow("SELECT id FROM tracks WHERE id=$1 FOR UPDATE", track_id)
        if not existing:
            raise HTTPException(404, "Трек не найден")
        artist_id = await conn.fetchval("SELECT id FROM artists WHERE name=$1 ORDER BY id LIMIT 1", artist_name)
        if artist_id is None:
            artist_id = await conn.fetchval("INSERT INTO artists (name) VALUES ($1) RETURNING id", artist_name)
        await conn.execute("""
            UPDATE tracks SET title=$2, lyrics=$3,
                album_id=CASE WHEN artist_id=$4 THEN album_id ELSE NULL END, artist_id=$4
            WHERE id=$1
        """, track_id, title, body.lyrics, artist_id)
    await invalidate_search()
    return ok({"id": track_id})


@app.delete("/internal/tracks/{track_id}")
async def delete_track(track_id: int, _user: dict = Depends(require_track_manager)):
    deleted = await pool.fetchval("DELETE FROM tracks WHERE id=$1 RETURNING id", track_id)
    if deleted is not None:
        await invalidate_search()
    return ok({"id": track_id})


# ---------- Плейлисты ----------
@app.get("/playlists")
async def list_playlists(user: dict = Depends(get_current_user)):
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT p.id, p.title, p.created_at,
                      (SELECT COUNT(*) FROM playlist_tracks pt WHERE pt.playlist_id = p.id) AS tracks_count
               FROM playlists p WHERE p.user_id=$1 ORDER BY p.created_at DESC""",
            user["id"],
        )
    return ok([dict(r) for r in rows])


@app.post("/playlists")
async def create_playlist(body: PlaylistIn, user: dict = Depends(get_current_user)):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO playlists (user_id, title) VALUES ($1,$2) RETURNING id, title, created_at",
            user["id"], body.title,
        )
    return ok(dict(row))


@app.put("/playlists/{playlist_id}")
async def rename_playlist(
    playlist_id: int, body: PlaylistIn, user: dict = Depends(get_current_user)
):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT user_id FROM playlists WHERE id=$1", playlist_id
        )
        if not row:
            raise HTTPException(404, "playlist not found")
        if row["user_id"] != user["id"]:
            raise HTTPException(403, "forbidden")
        updated = await conn.fetchrow(
            "UPDATE playlists SET title=$1 WHERE id=$2 RETURNING id, title",
            body.title, playlist_id,
        )
    return ok(dict(updated))


@app.delete("/playlists/{playlist_id}")
async def delete_playlist(playlist_id: int, user: dict = Depends(get_current_user)):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT user_id FROM playlists WHERE id=$1", playlist_id
        )
        if not row:
            raise HTTPException(404, "playlist not found")
        if row["user_id"] != user["id"]:
            raise HTTPException(403, "forbidden")
        await conn.execute("DELETE FROM playlists WHERE id=$1", playlist_id)
    return ok({"message": "deleted"})


@app.get("/playlists/{playlist_id}")
async def get_playlist(playlist_id: int, user: dict = Depends(get_current_user)):
    async with pool.acquire() as conn:
        pl = await conn.fetchrow(
            "SELECT id, user_id, title, created_at FROM playlists WHERE id=$1",
            playlist_id,
        )
        if not pl:
            raise HTTPException(404, "playlist not found")
        if pl["user_id"] != user["id"]:
            raise HTTPException(403, "forbidden")
        tracks = await conn.fetch(
            """SELECT t.id, t.title, t.duration_sec, pt.position
               FROM playlist_tracks pt
               JOIN tracks t ON t.id = pt.track_id
               WHERE pt.playlist_id=$1 ORDER BY pt.position""",
            playlist_id,
        )
    data = dict(pl)
    data.pop("user_id", None)
    data["tracks"] = [dict(t) for t in tracks]
    return ok(data)


@app.post("/playlists/{playlist_id}/tracks")
async def add_track_to_playlist(
    playlist_id: int, body: PlaylistTrackIn, user: dict = Depends(get_current_user)
):
    async with pool.acquire() as conn:
        pl = await conn.fetchrow(
            "SELECT user_id FROM playlists WHERE id=$1", playlist_id
        )
        if not pl:
            raise HTTPException(404, "playlist not found")
        if pl["user_id"] != user["id"]:
            raise HTTPException(403, "forbidden")
        track = await conn.fetchval("SELECT 1 FROM tracks WHERE id=$1", body.track_id)
        if not track:
            raise HTTPException(404, "track not found")
        pos = await conn.fetchval(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM playlist_tracks WHERE playlist_id=$1",
            playlist_id,
        )
        try:
            await conn.execute(
                "INSERT INTO playlist_tracks (playlist_id, track_id, position) VALUES ($1,$2,$3)",
                playlist_id, body.track_id, pos,
            )
        except asyncpg.UniqueViolationError:
            raise HTTPException(409, "track already in playlist")
    return ok({"message": "added", "position": pos})


@app.delete("/playlists/{playlist_id}/tracks/{track_id}")
async def remove_track_from_playlist(
    playlist_id: int, track_id: int, user: dict = Depends(get_current_user)
):
    async with pool.acquire() as conn:
        pl = await conn.fetchrow(
            "SELECT user_id FROM playlists WHERE id=$1", playlist_id
        )
        if not pl:
            raise HTTPException(404, "playlist not found")
        if pl["user_id"] != user["id"]:
            raise HTTPException(403, "forbidden")
        result = await conn.execute(
            "DELETE FROM playlist_tracks WHERE playlist_id=$1 AND track_id=$2",
            playlist_id, track_id,
        )
    if result == "DELETE 0":
        raise HTTPException(404, "track not in playlist")
    return ok({"message": "removed"})


# ---------- Библиотека ----------
@app.get("/library")
async def get_library(user: dict = Depends(get_current_user)):
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT t.id, t.title, t.duration_sec, ul.added_at
               FROM user_library ul
               JOIN tracks t ON t.id = ul.track_id
               WHERE ul.user_id=$1 ORDER BY ul.added_at DESC""",
            user["id"],
        )
    return ok([dict(r) for r in rows])


@app.post("/library/{track_id}")
async def add_to_library(track_id: int, user: dict = Depends(get_current_user)):
    async with pool.acquire() as conn:
        track = await conn.fetchval("SELECT 1 FROM tracks WHERE id=$1", track_id)
        if not track:
            raise HTTPException(404, "track not found")
        try:
            await conn.execute(
                "INSERT INTO user_library (user_id, track_id) VALUES ($1,$2)",
                user["id"], track_id,
            )
        except asyncpg.UniqueViolationError:
            raise HTTPException(409, "already in library")
    return ok({"message": "added"})


@app.delete("/library/{track_id}")
async def remove_from_library(track_id: int, user: dict = Depends(get_current_user)):
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM user_library WHERE user_id=$1 AND track_id=$2",
            user["id"], track_id,
        )
    if result == "DELETE 0":
        raise HTTPException(404, "not in library")
    return ok({"message": "removed"})

@app.get("/tracks")
async def list_tracks(limit: int = 50, offset: int = 0):
    async with pool.acquire() as conn:
        total = await conn.fetchval("SELECT COUNT(*) FROM tracks")
        rows = await conn.fetch(
            """SELECT t.id, t.title, t.duration_sec, t.lyrics,
                      ar.id AS artist_id, ar.name AS artist_name,
                      al.id AS album_id, al.title AS album_title
               FROM tracks t
               JOIN artists ar ON ar.id = t.artist_id
               LEFT JOIN albums al ON al.id = t.album_id
               ORDER BY t.created_at DESC
               LIMIT $1 OFFSET $2""",
            limit, offset,
        )
    return ok({
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [dict(r) for r in rows],
    })
