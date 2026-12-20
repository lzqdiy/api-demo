from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timedelta
from math import ceil

import os
import base64
from typing import Literal
import json
from urllib.error import HTTPError
from urllib.request import Request as APIRequest, urlopen
from functools import lru_cache
from uuid import UUID, uuid4

import psycopg
from dotenv import load_dotenv
import auth
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field, HttpUrl, StrictInt
from psycopg.rows import dict_row
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

load_dotenv(Path(__file__).with_name(".env"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    auth.initialize_admin()
    yield


app = FastAPI(lifespan=lifespan)
app.include_router(auth.router)
protected = APIRouter(dependencies=[Depends(auth.current_user)])

web = Path(__file__).parent / "front-demo" / "dist"
if (web / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/bookmarks", include_in_schema=False)
    @app.get("/users", include_in_schema=False)
    @app.get("/calculator", include_in_schema=False)
    def homepage():
        return FileResponse(web / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/hello")
def hello():
    return {"message": "Hello World"}

@app.get("/health")
def health():
    return {"status": "I amOK"}

@app.get("/add")
def add(a: int, b: int):
    return {"result": a + b}


class Operands(BaseModel):
    a: StrictInt
    b: StrictInt


@lru_cache(maxsize=1)
def initialize(url: str):
    with psycopg.connect(url, connect_timeout=4) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS calculator_display (
                browser_id uuid PRIMARY KEY,
                formula text NOT NULL,
                result text NOT NULL,
                updated_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS last_calculation (
                browser_id uuid PRIMARY KEY,
                a bigint NOT NULL,
                b bigint NOT NULL,
                formula text NOT NULL,
                result bigint NOT NULL CHECK (result = a + b),
                updated_at timestamptz NOT NULL DEFAULT now()
            )
        """)


@lru_cache(maxsize=1)
def initialize_bookmarks(url: str):
    with psycopg.connect(url, connect_timeout=4) as conn:
        # Serialize first use across workers and leave the legacy table intact.
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('shared_bookmarks'))")
        existing = conn.execute("SELECT to_regclass('shared_bookmarks')").fetchone()[0]
        conn.execute("""
            CREATE TABLE IF NOT EXISTS shared_bookmarks (
                name text NOT NULL,
                url text PRIMARY KEY,
                updated_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        if not existing and conn.execute("SELECT to_regclass('bookmarks')").fetchone()[0]:
            conn.execute("""
                INSERT INTO shared_bookmarks (name, url, updated_at)
                SELECT DISTINCT ON (url) name, url, updated_at FROM bookmarks
                ORDER BY url, updated_at DESC, browser_id
            """)
        if "id" not in [col.name for col in conn.execute("SELECT * FROM shared_bookmarks LIMIT 0").description]:
            conn.execute("""
                ALTER TABLE shared_bookmarks
                ADD COLUMN id bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
                ADD COLUMN position bigint
            """)
            # Preserve the previous order. New rows use their increasing id as rank.
            conn.execute("""
                WITH ranked AS (
                    SELECT id, row_number() OVER (ORDER BY updated_at DESC, url) AS n
                    FROM shared_bookmarks
                )
                UPDATE shared_bookmarks b SET position = -ranked.n
                FROM ranked WHERE b.id = ranked.id
            """)


def query(sql, params, *, setup=initialize, many=False):
    url = os.getenv("DATABASE_URL")
    if not url:
        raise HTTPException(503, "Database not configured")
    try:
        setup(url)
        with psycopg.connect(url, connect_timeout=4, row_factory=dict_row) as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchall() if many else cursor.fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "URL already bookmarked") from None
    except psycopg.Error:
        raise HTTPException(503, "Database unavailable") from None


def browser_id(request: Request):
    try:
        return UUID(request.cookies.get("calculator_id", ""))
    except ValueError:
        return None


@protected.get("/calculations/last")
def last_calculation(request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    key = browser_id(request)
    if key is None:
        return None
    row = query("""
        SELECT json_build_object('formula', formula, 'result', result) AS display, updated_at
        FROM calculator_display WHERE browser_id = %s
        UNION ALL
        SELECT json_build_object('formula', formula, 'result', result, 'a', a, 'b', b), updated_at
        FROM last_calculation WHERE browser_id = %s
        ORDER BY updated_at DESC LIMIT 1
    """, (key, key))
    return row["display"] if row else None


class CalculatorDisplay(BaseModel):
    formula: str = Field(min_length=1, max_length=160, pattern=r"^[0-9.e+×÷%²√() -]+$")
    result: str = Field(max_length=64, pattern=r"^-?[0-9]+(\.[0-9]+)?(e[+-]?[0-9]{1,3})?$")


@protected.post("/calculations")
def save_display(data: CalculatorDisplay, request: Request, response: Response):
    key = browser_id(request) or uuid4()
    saved = query("""
        INSERT INTO calculator_display (browser_id, formula, result) VALUES (%s, %s, %s)
        ON CONFLICT (browser_id) DO UPDATE SET
            formula = EXCLUDED.formula, result = EXCLUDED.result, updated_at = now()
        RETURNING formula, result
    """, (key, data.formula, data.result))
    response.set_cookie("calculator_id", str(key), max_age=365 * 86400,
                        httponly=True, samesite="lax", secure=request.url.scheme == "https")
    response.headers["Cache-Control"] = "private, no-store"
    return saved


@protected.post("/add")
def save_addition(values: Operands, request: Request, response: Response):
    a, b = values.a, values.b
    result = a + b
    if max(abs(a), abs(b), abs(result)) > 2**53 - 1:
        raise HTTPException(422, "Outside safe integer range")
    key = browser_id(request) or uuid4()
    formula = f"{a} + {b}" if b >= 0 else f"{a} + ({b})"
    saved = query("""
        INSERT INTO last_calculation (browser_id, a, b, formula, result)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (browser_id) DO UPDATE SET
            a = EXCLUDED.a, b = EXCLUDED.b, formula = EXCLUDED.formula,
            result = EXCLUDED.result, updated_at = now()
        RETURNING a, b, formula, result
    """, (key, a, b, formula, result))
    response.set_cookie("calculator_id", str(key), max_age=365 * 86400,
                        httponly=True, samesite="lax", secure=request.url.scheme == "https")
    response.headers["Cache-Control"] = "private, no-store"
    return saved


class BookmarkInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: HttpUrl

    def values(self):
        name = self.name.strip()
        if not name or "\x00" in name:
            raise HTTPException(422, "Invalid website name")
        return name, str(self.url)


@protected.get("/api/bookmarks")
def bookmarks(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return query("""
        SELECT id, name, url FROM shared_bookmarks
        ORDER BY COALESCE(position, id) DESC
    """, (), setup=initialize_bookmarks, many=True)


@protected.post("/api/bookmarks")
def save_bookmark(data: BookmarkInput):
    return query("""
        INSERT INTO shared_bookmarks (name, url) VALUES (%s, %s)
        ON CONFLICT (url) DO UPDATE SET
            name = EXCLUDED.name, position = EXCLUDED.id, updated_at = now()
        RETURNING id, name, url
    """, data.values(), setup=initialize_bookmarks)


def change_bookmark(sql, params):
    result = query(sql, params, setup=initialize_bookmarks)
    if not result:
        raise HTTPException(404, "Bookmark not found")
    return result


@protected.put("/api/bookmarks/{bookmark_id}")
def edit_bookmark(bookmark_id: int, data: BookmarkInput):
    return change_bookmark("""
        UPDATE shared_bookmarks SET name = %s, url = %s, updated_at = now()
        WHERE id = %s RETURNING id, name, url
    """, (*data.values(), bookmark_id))


@protected.delete("/api/bookmarks/{bookmark_id}")
def delete_bookmark(bookmark_id: int):
    return change_bookmark("""
        DELETE FROM shared_bookmarks WHERE id = %s RETURNING id
    """, (bookmark_id,))


@protected.post("/api/bookmarks/{bookmark_id}/swap/{other_id}")
def swap_bookmarks(bookmark_id: int, other_id: int):
    return change_bookmark("""
        WITH pair AS (
            SELECT id, COALESCE(position, id) AS rank FROM shared_bookmarks
            WHERE id IN (%s, %s) ORDER BY id FOR UPDATE
        )
        UPDATE shared_bookmarks b SET position = other.rank
        FROM pair current_row JOIN pair other ON current_row.id <> other.id
        WHERE b.id = current_row.id RETURNING b.id
    """, (bookmark_id, other_id))


class ChatInput(BaseModel):
    conversation_id: UUID | None = None
    message: str = Field(default="", max_length=8000)
    image: str | None = Field(default=None, max_length=2800000)


@lru_cache(maxsize=1)
def init_chat(url):
    with psycopg.connect(url, connect_timeout=4) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_avatars (
                role text PRIMARY KEY CHECK (role IN ('user', 'bot')),
                version uuid NOT NULL,
                image bytea NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_turns (
                conversation_id uuid NOT NULL,
                turn_no integer NOT NULL,
                question text NOT NULL,
                reply text NOT NULL,
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                PRIMARY KEY (conversation_id, turn_no)
            )
        """)
        conn.execute("ALTER TABLE chat_turns ADD COLUMN IF NOT EXISTS image bytea")


def chat_query(sql, params=(), *, lock_id=None):
    url = os.getenv("DATABASE_URL")
    if not url:
        raise HTTPException(503, "请配置 DATABASE_URL")
    try:
        init_chat(url)
        with psycopg.connect(url, connect_timeout=4, row_factory=dict_row) as conn:
            # Serialize deletion and final writes without locking during model calls.
            if lock_id is not None:
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (lock_id.int >> 65,))
            return conn.execute(sql, params).fetchall()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "对话已更新，请查看后重新发送") from None
    except psycopg.Error:
        raise HTTPException(503, "聊天数据库不可用，请检查 PostgreSQL") from None


AvatarRole = Literal["user", "bot"]


class AvatarInput(BaseModel):
    image: str | None = Field(max_length=120000)


@protected.get("/api/avatars/{role}")
def avatar(role: AvatarRole):
    rows = chat_query("SELECT image FROM chat_avatars WHERE role = %s", (role,))
    if not rows:
        raise HTTPException(404, "当前使用默认头像")
    return Response(bytes(rows[0]["image"]), media_type="image/jpeg",
                    headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})


@protected.put("/api/avatars/{role}", dependencies=[Depends(auth.admin)])
def update_avatar(role: AvatarRole, data: AvatarInput):
    if data.image is None:
        chat_query("DELETE FROM chat_avatars WHERE role = %s RETURNING role", (role,))
        return {"version": None}
    try:
        raw = base64.b64decode(data.image, validate=True)
    except ValueError:
        raise HTTPException(422, "头像编码无效") from None
    if not raw.startswith(b"\xff\xd8\xff") or not raw.endswith(b"\xff\xd9"):
        raise HTTPException(422, "请上传 JPEG 图片")
    return chat_query("""
        INSERT INTO chat_avatars (role, version, image) VALUES (%s, %s, %s)
        ON CONFLICT (role) DO UPDATE SET version = excluded.version, image = excluded.image
        RETURNING version
    """, (role, uuid4(), raw))[0]


@protected.get("/api/chat")
def conversations(response: Response):
    response.headers["Cache-Control"] = "no-store"
    versions = chat_query("SELECT role, version FROM chat_avatars")
    response.headers["X-Avatars"] = json.dumps({r["role"]: str(r["version"]) for r in versions})
    return chat_query("""
        SELECT f.conversation_id, coalesce(nullif(left(f.question, 32), ''), '[图片]') AS title,
               coalesce(nullif(left(t.reply, 80), ''), '[图片]') AS preview, t.created_at, t.turn_no
        FROM chat_turns f
        CROSS JOIN LATERAL (
            SELECT reply, created_at, turn_no FROM chat_turns
            WHERE conversation_id = f.conversation_id ORDER BY turn_no DESC LIMIT 1
        ) t
        WHERE f.turn_no = 1 ORDER BY t.created_at DESC
    """)


@protected.get("/api/chat/{conversation_id}")
def history(conversation_id: UUID, response: Response, after: int = 0):
    response.headers["Cache-Control"] = "no-store"
    return chat_query("""
        SELECT conversation_id, turn_no, question, reply, created_at, image IS NOT NULL AS has_image
        FROM chat_turns WHERE conversation_id = %s AND turn_no > %s
        ORDER BY turn_no
    """, (conversation_id, after))


@protected.get("/api/chat/{conversation_id}/{turn_no}/image")
def chat_image(conversation_id: UUID, turn_no: int):
    rows = chat_query("""
        SELECT image FROM chat_turns
        WHERE conversation_id = %s AND turn_no = %s AND image IS NOT NULL
    """, (conversation_id, turn_no))
    if not rows:
        raise HTTPException(404, "图片不存在")
    return Response(bytes(rows[0]["image"]), media_type="image/jpeg",
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


# Rolling 60 seconds, then calendar day and month in Japan.
def load_ai_limits(env):
    def limit(key, default):
        if key not in env:
            return default
        raw = env[key].strip()
        if raw.isascii() and raw.isdecimal() and len(raw) <= 10:
            value = int(raw)
            if 1 <= value <= 2147483647:  # PostgreSQL integer counters
                return value
        raise RuntimeError(f"{key} 必须是 1 到 2147483647 之间的整数")

    return {
        "user": (
            limit("AI_USER_MINUTE_LIMIT", 5),
            limit("AI_USER_DAILY_LIMIT", 50),
            limit("AI_USER_MONTHLY_LIMIT", 1000),
        ),
        "admin": (
            limit("AI_ADMIN_MINUTE_LIMIT", 20),
            limit("AI_ADMIN_DAILY_LIMIT", 200),
            limit("AI_ADMIN_MONTHLY_LIMIT", 5000),
        ),
    }


AI_LIMITS = load_ai_limits(os.environ)


LIMIT_PERIODS = ("minute", "daily", "monthly")


@protected.get("/api/auth/users/limits", dependencies=[Depends(auth.admin)])
def users_with_limits():
    with auth.database() as db:
        rows = db.execute("""
            SELECT username, role, minute_limit AS minute, daily_limit AS daily, monthly_limit AS monthly
            FROM app_users LEFT JOIN ai_user_limits USING (username)
            ORDER BY role, username
        """).fetchall()
    return {"defaults": {role: dict(zip(LIMIT_PERIODS, limits)) for role, limits in AI_LIMITS.items()},
            "users": rows}


def next_usage(previous, now, role, overrides=None):
    defaults = AI_LIMITS[role]
    limits = overrides or {}
    minute_limit, day_limit, month_limit = (
        limits.get(period) or default for period, default in zip(LIMIT_PERIODS, defaults)
    )
    today = now.date()
    daily = monthly = 0
    recent = []
    if previous:
        day = previous["usage_date"]
        if day == today:
            daily = previous["daily"]
        if (day.year, day.month) == (today.year, today.month):
            monthly = previous["monthly"]
        recent = sorted(t for t in previous["recent"] if t > now - timedelta(seconds=60))

    def reject(message, until):
        seconds = max(1, ceil((until - now).total_seconds()))
        raise HTTPException(429, message, headers={"Retry-After": str(seconds)})

    midnight = datetime.combine(today, datetime.min.time())
    if monthly >= month_limit:
        next_month = (midnight.replace(day=1) + timedelta(days=32)).replace(day=1)
        reject(f"本月已达 {month_limit} 次调用上限，日本时间下月 1 日零点恢复", next_month)
    if daily >= day_limit:
        reject(f"今日已达 {day_limit} 次调用上限，日本时间明日零点恢复", midnight + timedelta(days=1))
    if len(recent) >= minute_limit:
        reject(f"最近 60 秒已达 {minute_limit} 次调用上限，请稍后重试",
               recent[-minute_limit] + timedelta(seconds=60))
    return today, daily + 1, monthly + 1, recent + [now]


def reserve_ai_call(username):
    # Lock the account even for its first request. Commit before contacting DeepSeek.
    with auth.database() as db:
        account = db.execute("SELECT role FROM app_users WHERE username=%s FOR UPDATE",
                             (username,)).fetchone()
        if not account:
            raise HTTPException(401, "请重新登录")
        now = db.execute("SELECT clock_timestamp() AT TIME ZONE 'Asia/Tokyo' AS local_time").fetchone()
        previous = db.execute("SELECT * FROM ai_usage WHERE username=%s", (username,)).fetchone()
        overrides = db.execute("""
            SELECT minute_limit AS minute, daily_limit AS daily, monthly_limit AS monthly
            FROM ai_user_limits WHERE username=%s
        """, (username,)).fetchone()
        usage = next_usage(previous, now["local_time"], account["role"], overrides)
        db.execute("""
            INSERT INTO ai_usage (username, usage_date, daily, monthly, recent)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (username) DO UPDATE SET
                usage_date=excluded.usage_date, daily=excluded.daily,
                monthly=excluded.monthly, recent=excluded.recent
        """, (username, *usage))


def deepseek(messages, username):
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        raise HTTPException(503, "请在服务端 .env 中设置 DEEPSEEK_API_KEY 并重启服务")
    model = os.getenv("DEEPSEEK_MODEL") or "deepseek-flash"
    if isinstance(messages[-1]["content"], list):
        model = "deepseek-flash"
    request = APIRequest("https://api.deepseek.com/chat/completions",
                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                         data=json.dumps({
                             "model": model,
                             "messages": messages, "thinking": {"type": "disabled"},
                             "max_tokens": 4096,
                         }).encode())
    reserve_ai_call(username)
    try:
        with urlopen(request, timeout=90) as result:
            choice = json.load(result)["choices"][0]
            reply = choice["message"]["content"]
            if isinstance(reply, str) and reply.strip() and choice["finish_reason"] == "stop":
                return reply.strip()
    except HTTPError as exc:
        errors = {401: "DeepSeek 密钥无效", 402: "DeepSeek 余额不足", 429: "请求过于频繁，请稍后再试"}
        raise HTTPException(502, errors.get(exc.code, "DeepSeek 请求失败，请稍后再试")) from None
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        raise HTTPException(502, "DeepSeek 连接或响应异常，请重试") from None
    raise HTTPException(502, "DeepSeek 未返回完整回复，请缩短问题后重试")


@protected.delete("/api/chat/{conversation_id}", dependencies=[Depends(auth.admin)])
def clear_chat(conversation_id: UUID):
    return chat_query("""
        WITH removed AS (
            DELETE FROM chat_turns WHERE conversation_id = %s RETURNING 1
        )
        SELECT count(*) AS deleted FROM removed
    """, (conversation_id,), lock_id=conversation_id)[0]


@protected.post("/api/chat")
def send_chat(data: ChatInput, user=Depends(auth.current_user)):
    question = data.message.strip()
    image = None
    if data.image is not None:
        try:
            image = base64.b64decode(data.image, validate=True)
        except ValueError:
            raise HTTPException(422, "图片编码无效") from None
        if not image.startswith(b"\xff\xd8\xff") or not image.endswith(b"\xff\xd9"):
            raise HTTPException(422, "图片格式无效")
    if (not question and not image) or "\x00" in question:
        raise HTTPException(422, "请输入有效消息")
    cid = data.conversation_id or uuid4()
    turns = chat_query("""
        SELECT turn_no, question, reply FROM chat_turns
        WHERE conversation_id = %s ORDER BY turn_no DESC LIMIT 10
    """, (cid,))
    if data.conversation_id and not turns:
        raise HTTPException(404, "对话不存在")
    messages = []
    for turn in reversed(turns):
        if not turn["question"]:
            continue
        messages.extend([{"role": "user", "content": turn["question"]},
                         {"role": "assistant", "content": turn["reply"]}])
    content = question
    if image:
        question = question or "请描述这张图片，并提取其中清晰可见的文字。"
        content = [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data.image}},
        ]
    messages.append({"role": "user", "content": content})
    reply = deepseek(messages, user["username"])
    number = turns[0]["turn_no"] + 1 if turns else 1
    saved = chat_query("""
        INSERT INTO chat_turns (conversation_id, turn_no, question, reply, image)
        SELECT %s, %s, %s, %s, %s
        WHERE %s OR EXISTS (SELECT 1 FROM chat_turns WHERE conversation_id = %s AND turn_no = 1)
        RETURNING conversation_id, turn_no, question, reply, created_at, image IS NOT NULL AS has_image
    """, (cid, number, question, reply, image, number == 1, cid), lock_id=cid)
    if not saved:
        raise HTTPException(409, "该对话已被清除，消息未保存")
    return saved[0]


app.include_router(protected)
