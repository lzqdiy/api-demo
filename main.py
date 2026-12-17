from pathlib import Path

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
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field, HttpUrl, StrictInt
from psycopg.rows import dict_row
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

load_dotenv(Path(__file__).with_name(".env"))
app = FastAPI()

web = Path(__file__).parent / "front-demo" / "dist"
if (web / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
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
        if conn.execute("SELECT to_regclass('shared_bookmarks')").fetchone()[0]:
            return
        conn.execute("""
            CREATE TABLE shared_bookmarks (
                name text NOT NULL,
                url text PRIMARY KEY,
                updated_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        if conn.execute("SELECT to_regclass('bookmarks')").fetchone()[0]:
            conn.execute("""
                INSERT INTO shared_bookmarks (name, url, updated_at)
                SELECT DISTINCT ON (url) name, url, updated_at FROM bookmarks
                ORDER BY url, updated_at DESC, browser_id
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
    except psycopg.Error:
        raise HTTPException(503, "Database unavailable") from None


def browser_id(request: Request):
    try:
        return UUID(request.cookies.get("calculator_id", ""))
    except ValueError:
        return None


@app.get("/calculations/last")
def last_calculation(request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    key = browser_id(request)
    if key is None:
        return None
    return query(
        "SELECT a, b, formula, result FROM last_calculation WHERE browser_id = %s",
        (key,),
    )


@app.post("/add")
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


@app.get("/api/bookmarks")
def bookmarks(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return query("""
        SELECT name, url FROM shared_bookmarks
        ORDER BY updated_at DESC, url
    """, (), setup=initialize_bookmarks, many=True)


@app.post("/api/bookmarks")
def save_bookmark(data: BookmarkInput):
    name = data.name.strip()
    if not name or "\x00" in name:
        raise HTTPException(422, "Invalid website name")
    return query("""
        INSERT INTO shared_bookmarks (name, url) VALUES (%s, %s)
        ON CONFLICT (url) DO UPDATE SET
            name = EXCLUDED.name, updated_at = now()
        RETURNING name, url
    """, (name, str(data.url)), setup=initialize_bookmarks)


class ChatInput(BaseModel):
    conversation_id: UUID | None = None
    message: str = Field(min_length=1, max_length=8000)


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


@app.get("/api/avatars/{role}")
def avatar(role: AvatarRole):
    rows = chat_query("SELECT image FROM chat_avatars WHERE role = %s", (role,))
    if not rows:
        raise HTTPException(404, "当前使用默认头像")
    return Response(bytes(rows[0]["image"]), media_type="image/jpeg",
                    headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})


@app.put("/api/avatars/{role}")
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


@app.get("/api/chat")
def conversations(response: Response):
    response.headers["Cache-Control"] = "no-store"
    versions = chat_query("SELECT role, version FROM chat_avatars")
    response.headers["X-Avatars"] = json.dumps({r["role"]: str(r["version"]) for r in versions})
    return chat_query("""
        SELECT f.conversation_id, left(f.question, 32) AS title,
               left(t.reply, 80) AS preview, t.created_at, t.turn_no
        FROM chat_turns f
        CROSS JOIN LATERAL (
            SELECT reply, created_at, turn_no FROM chat_turns
            WHERE conversation_id = f.conversation_id ORDER BY turn_no DESC LIMIT 1
        ) t
        WHERE f.turn_no = 1 ORDER BY t.created_at DESC
    """)


@app.get("/api/chat/{conversation_id}")
def history(conversation_id: UUID, response: Response, after: int = 0):
    response.headers["Cache-Control"] = "no-store"
    return chat_query("""
        SELECT * FROM chat_turns WHERE conversation_id = %s AND turn_no > %s
        ORDER BY turn_no
    """, (conversation_id, after))


def deepseek(messages):
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        raise HTTPException(503, "请在服务端 .env 中设置 DEEPSEEK_API_KEY 并重启服务")
    request = APIRequest("https://api.deepseek.com/chat/completions",
                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                         data=json.dumps({
                             "model": os.getenv("DEEPSEEK_MODEL") or "deepseek-flash",
                             "messages": messages, "thinking": {"type": "disabled"},
                             "max_tokens": 4096,
                         }).encode())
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


@app.delete("/api/chat/{conversation_id}")
def clear_chat(conversation_id: UUID):
    return chat_query("""
        WITH removed AS (
            DELETE FROM chat_turns WHERE conversation_id = %s RETURNING 1
        )
        SELECT count(*) AS deleted FROM removed
    """, (conversation_id,), lock_id=conversation_id)[0]


@app.post("/api/chat")
def send_chat(data: ChatInput):
    question = data.message.strip()
    if not question or "\x00" in question:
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
        messages.extend([{"role": "user", "content": turn["question"]},
                         {"role": "assistant", "content": turn["reply"]}])
    messages.append({"role": "user", "content": question})
    reply = deepseek(messages)
    number = turns[0]["turn_no"] + 1 if turns else 1
    saved = chat_query("""
        INSERT INTO chat_turns (conversation_id, turn_no, question, reply)
        SELECT %s, %s, %s, %s
        WHERE %s OR EXISTS (SELECT 1 FROM chat_turns WHERE conversation_id = %s AND turn_no = 1)
        RETURNING *
    """, (cid, number, question, reply, number == 1, cid), lock_id=cid)
    if not saved:
        raise HTTPException(409, "该对话已被清除，消息未保存")
    return saved[0]
