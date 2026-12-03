import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import asyncpg
import redis.asyncio as aioredis
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr, Field

# ---------- Конфиг ----------
DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ["REDIS_URL"]
JWT_SECRET = os.environ["JWT_SECRET"]
JWT_ALG = os.getenv("JWT_ALG", "HS256")
ACCESS_TTL_MIN = int(os.getenv("ACCESS_TTL_MIN", "15"))
REFRESH_TTL_DAYS = int(os.getenv("REFRESH_TTL_DAYS", "7"))

pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer = HTTPBearer(auto_error=False)

app = FastAPI(
    title="auth-service",
    root_path="/api/auth"
)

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


# ---------- Единый формат ответа ----------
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


# ---------- JWT ----------
def make_access(user_id: int, email: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ACCESS_TTL_MIN)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


def make_refresh(user_id: int) -> str:
    # refresh — случайная строка, хранится в Redis; JWT не нужен
    return secrets.token_urlsafe(48)


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> dict:
    if creds is None:
        raise HTTPException(401, "unauthorized")
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=[JWT_ALG])
    except JWTError:
        raise HTTPException(401, "invalid token")
    if payload.get("type") != "access":
        raise HTTPException(401, "invalid token type")
    return {"id": int(payload["sub"]), "email": payload["email"]}


# ---------- Схемы ----------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterIn(BaseModel):
    email: EmailStr
    username: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


# ---------- Эндпоинты ----------
@app.get("/health")
async def health():
    return ok({"service": "auth"})


@app.post("/register")
async def register(body: RegisterIn):
    # ФТ 1.2 — уникальность email и username
    # ФТ 1.3 — формат email и пароль >= 8 (Pydantic уже проверил)
    async with pool.acquire() as conn:
        existing = await conn.fetchrow(
            "SELECT email, username FROM users WHERE email=$1 OR username=$2",
            body.email, body.username,
        )
        if existing:
            if existing["email"] == body.email:
                raise HTTPException(409, "email already taken")
            raise HTTPException(409, "username already taken")

        # ФТ 1.4 — храним только хэш
        password_hash = pwd_ctx.hash(body.password)
        row = await conn.fetchrow(
            """INSERT INTO users (email, username, password_hash)
               VALUES ($1, $2, $3)
               RETURNING id, email, username, created_at""",
            body.email, body.username, password_hash,
        )
    return ok({
        "id": row["id"],
        "email": row["email"],
        "username": row["username"],
        "created_at": row["created_at"].isoformat(),
    })


@app.post("/login")
async def login(body: LoginIn):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, email, username, password_hash FROM users WHERE email=$1",
            body.email,
        )
    # ФТ 1.9 — не уточняем, что именно неверно
    if not row or not pwd_ctx.verify(body.password, row["password_hash"]):
        raise HTTPException(401, "invalid credentials")

    access = make_access(row["id"], row["email"])
    refresh = make_refresh(row["id"])
    # ТЗ 7.3 — refresh:<user_id>
    await redis.set(f"refresh:{row['id']}", refresh, ex=REFRESH_TTL_DAYS * 86400)

    return ok({
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "bearer",
        "expires_in": ACCESS_TTL_MIN * 60,
    })


@app.post("/refresh")
async def refresh_token(body: RefreshIn):
    # Ищем user_id по refresh-токену (перебор ключей — ок для учебного проекта)
    async for key in redis.scan_iter(match="refresh:*"):
        stored = await redis.get(key)
        if stored == body.refresh_token:
            user_id = int(key.split(":", 1)[1])
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT id, email FROM users WHERE id=$1", user_id
                )
            if not row:
                raise HTTPException(401, "invalid refresh token")
            return ok({
                "access_token": make_access(row["id"], row["email"]),
                "token_type": "bearer",
                "expires_in": ACCESS_TTL_MIN * 60,
            })
    raise HTTPException(401, "invalid refresh token")


@app.post("/logout")
async def logout(user: dict = Depends(get_current_user)):
    # ФТ 1.7 — аннулируем refresh
    await redis.delete(f"refresh:{user['id']}")
    return ok({"message": "logged out"})


@app.get("/me")
async def me(user: dict = Depends(get_current_user)):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, email, username, created_at FROM users WHERE id=$1",
            user["id"],
        )
    if not row:
        raise HTTPException(401, "user not found")
    return ok({
        "id": row["id"],
        "email": row["email"],
        "username": row["username"],
        "created_at": row["created_at"].isoformat(),
    })