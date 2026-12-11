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
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("""
            ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'user'
                CHECK (role IN ('user', 'manager', 'admin'));
            ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 0;
            CREATE TABLE IF NOT EXISTS auth_setup (name TEXT PRIMARY KEY);
        """)
        if os.getenv("ENABLE_DEMO_ACCOUNTS") == "1":
            seeded = await conn.fetchval("""
                INSERT INTO auth_setup (name) VALUES ('demo-roles-v1')
                ON CONFLICT DO NOTHING RETURNING name
            """)
            if seeded:
                for role in ("admin", "manager"):
                    await conn.execute("""
                        INSERT INTO users (email, username, password_hash, role)
                        VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING
                    """, f"{role}@music.example", role, pwd_ctx.hash(role), role)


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
def make_access(user_id: int, email: str, session_version: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        "version": session_version,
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
        user_id = int(payload["sub"])
    except (JWTError, KeyError, TypeError, ValueError):
        raise HTTPException(401, "invalid token")
    if payload.get("type") != "access":
        raise HTTPException(401, "invalid token type")
    row = await pool.fetchrow(
        "SELECT id, email, username, role, created_at, session_version FROM users WHERE id=$1",
        user_id,
    )
    if not row or row["session_version"] != payload.get("version", 0):
        raise HTTPException(401, "invalid session")
    return dict(row)


def require_admin(user: dict = Depends(get_current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Требуется роль администратора")
    return user


def account_data(row):
    return {
        "id": row["id"],
        "email": row["email"],
        "username": row["username"],
        "role": row["role"],
        "created_at": row["created_at"].isoformat(),
    }


# ---------- Схемы ----------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterIn(BaseModel):
    email: EmailStr
    username: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr | None = None
    login: str | None = Field(default=None, max_length=255)
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class AccountUpdate(BaseModel):
    username: str | None = Field(default=None, min_length=2, max_length=100)
    password: str | None = Field(default=None, min_length=8, max_length=72)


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
    login_name = (body.login or body.email or "").strip()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id, email, password_hash, session_version FROM users
               WHERE email=$1 OR username=$1 ORDER BY (email=$1) DESC LIMIT 1""",
            login_name,
        )
    # ФТ 1.9 — не уточняем, что именно неверно
    if not row or not pwd_ctx.verify(body.password, row["password_hash"]):
        raise HTTPException(401, "invalid credentials")

    access = make_access(row["id"], row["email"], row["session_version"])
    refresh = make_refresh(row["id"])
    # ТЗ 7.3 — refresh:<user_id>
    await redis.set(
        f"refresh:{row['id']}", f"{row['session_version']}:{refresh}",
        ex=REFRESH_TTL_DAYS * 86400,
    )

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
        if not stored:
            continue
        version, separator, token = stored.partition(":")
        if not separator:
            version, token = "0", stored
        if secrets.compare_digest(token.encode(), body.refresh_token.encode()):
            user_id = int(key.split(":", 1)[1])
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT id, email, session_version FROM users WHERE id=$1", user_id
                )
            if not row or str(row["session_version"]) != version:
                raise HTTPException(401, "invalid refresh token")
            return ok({
                "access_token": make_access(row["id"], row["email"], row["session_version"]),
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
    return ok(account_data(user))


@app.get("/users")
async def list_users(_admin: dict = Depends(require_admin)):
    rows = await pool.fetch("SELECT id, email, username, role, created_at FROM users ORDER BY id")
    return ok([account_data(row) for row in rows])


@app.patch("/users/{user_id}")
async def update_user(user_id: int, body: AccountUpdate, _admin: dict = Depends(require_admin)):
    username = body.username.strip() if body.username is not None else None
    if username is not None and len(username) < 2:
        raise HTTPException(400, "Имя должно содержать хотя бы два символа")
    if body.password is not None and len(body.password.encode()) > 72:
        raise HTTPException(400, "Пароль должен занимать не больше 72 байт")
    if username is None and body.password is None:
        raise HTTPException(400, "Укажи имя или новый пароль")
    password_hash = pwd_ctx.hash(body.password) if body.password is not None else None
    try:
        row = await pool.fetchrow("""
            UPDATE users SET username=COALESCE($2, username),
                password_hash=COALESCE($3::text, password_hash),
                session_version=session_version + CASE WHEN $3::text IS NULL THEN 0 ELSE 1 END
            WHERE id=$1 RETURNING id, email, username, role, created_at
        """, user_id, username, password_hash)
    except asyncpg.UniqueViolationError:
        raise HTTPException(409, "Это имя уже занято")
    if not row:
        raise HTTPException(404, "Пользователь не найден")
    return ok(account_data(row))


@app.delete("/users/{user_id}")
async def delete_user(user_id: int, admin: dict = Depends(require_admin)):
    if admin["id"] == user_id:
        raise HTTPException(400, "Нельзя удалить свой аккаунт")
    deleted = await pool.fetchval("DELETE FROM users WHERE id=$1 RETURNING id", user_id)
    if deleted is None:
        raise HTTPException(404, "Пользователь не найден")
    return ok({"id": deleted})
