"""PostgreSQL-backed login and local account administration."""
import argparse
import hashlib
import logging
import os
import secrets
from contextlib import contextmanager
from functools import lru_cache
from getpass import getpass
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Literal

import psycopg
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, SecretStr, ValidationError

router = APIRouter(prefix="/api/auth")
TTL = 7 * 86400
slots = BoundedSemaphore(4)


@lru_cache(maxsize=1)
def initialize(url):
    with psycopg.connect(url, connect_timeout=4) as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtext('app_auth'))")
        db.execute("""
            CREATE TABLE IF NOT EXISTS app_users (
                username text PRIMARY KEY, salt bytea NOT NULL, password_hash bytea NOT NULL,
                role text NOT NULL CHECK (role IN ('admin','user'))
            );
            CREATE TABLE IF NOT EXISTS ai_user_limits (
                username text PRIMARY KEY REFERENCES app_users ON DELETE CASCADE,
                minute_limit integer CHECK (minute_limit > 0),
                daily_limit integer CHECK (daily_limit > 0),
                monthly_limit integer CHECK (monthly_limit > 0)
            );
            CREATE TABLE IF NOT EXISTS ai_usage (
                username text PRIMARY KEY REFERENCES app_users ON DELETE CASCADE,
                usage_date date NOT NULL,
                daily integer NOT NULL,
                monthly integer NOT NULL,
                recent timestamp[] NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_sessions (
                digest bytea PRIMARY KEY,
                username text NOT NULL REFERENCES app_users ON DELETE CASCADE,
                expires_at timestamptz NOT NULL
            );
            CREATE INDEX IF NOT EXISTS app_sessions_expiry ON app_sessions(expires_at);
            CREATE TABLE IF NOT EXISTS login_attempts (
                address text PRIMARY KEY, attempts integer NOT NULL, until_at timestamptz NOT NULL
            )
        """)


@contextmanager
def database():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise HTTPException(503, "请配置 DATABASE_URL")
    try:
        initialize(url)
        with psycopg.connect(url, connect_timeout=4, row_factory=dict_row) as db:
            yield db
    except psycopg.Error:
        raise HTTPException(503, "认证数据库不可用") from None


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3, maxmem=67108864)


def digest(token):
    return hashlib.sha256(token.encode()).digest()


def check_write(request: Request):
    if request.method not in ("GET", "HEAD") and request.headers.get("X-App-Request") != "1":
        raise HTTPException(403, "缺少请求标识")


def current_user(request: Request, response: Response):
    token = request.cookies.get("session")
    if token:
        with database() as db:
            user = db.execute("""
                SELECT username, role FROM app_sessions JOIN app_users USING (username)
                WHERE digest = %s AND expires_at > now()
            """, (digest(token),)).fetchone()
        if user:
            response.headers["Cache-Control"] = "private, no-store"
            check_write(request)
            return user
    raise HTTPException(401, "请重新登录")


def admin(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "需要管理员权限")
    return user


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[^\s\x00]+$")
    password: SecretStr = Field(min_length=1, max_length=256)


def authenticate(name, password, address):
    with database() as db:
        db.execute("DELETE FROM login_attempts WHERE until_at <= now()")
        count = db.execute("""
            INSERT INTO login_attempts VALUES (%s, 1, now() + interval '5 minutes')
            ON CONFLICT (address) DO UPDATE SET attempts = login_attempts.attempts + 1
            RETURNING attempts
        """, (address,)).fetchone()["attempts"]
        row = db.execute("SELECT * FROM app_users WHERE username=%s", (name,)).fetchone()
    if count > 10:
        raise HTTPException(429, "登录尝试过多，请稍后再试")
    actual = derive(password, row["salt"] if row else bytes(16))
    if not row or not secrets.compare_digest(actual, row["password_hash"]):
        raise HTTPException(401, "用户名或密码错误")
    token = secrets.token_urlsafe(32)
    with database() as db:
        db.execute("DELETE FROM login_attempts WHERE address=%s", (address,))
        db.execute("DELETE FROM app_sessions WHERE expires_at <= now()")
        saved = db.execute("""
            INSERT INTO app_sessions
            SELECT %s, username, now() + %s * interval '1 second' FROM app_users
            WHERE username=%s AND password_hash=%s FOR SHARE
            RETURNING username
        """, (digest(token), TTL, name, actual)).fetchone()
        if not saved:
            raise HTTPException(401, "请重新登录")
    return token, {"username": name, "role": row["role"]}


@router.post("/login", dependencies=[Depends(check_write)])
def login(data: Credentials, request: Request, response: Response):
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "登录繁忙，请稍后再试")
    try:
        token, user = authenticate(data.username, data.password.get_secret_value(),
                                   request.client.host if request.client else "unknown")
    finally:
        slots.release()
    response.set_cookie("session", token, max_age=TTL, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https" or os.getenv("COOKIE_SECURE") == "1")
    response.headers["Cache-Control"] = "no-store"
    return user


@router.get("/me")
def me(user=Depends(current_user)):
    return user


@router.post("/logout", dependencies=[Depends(check_write)])
def logout(request: Request, response: Response):
    token = request.cookies.get("session")
    if token:
        with database() as db:
            db.execute("DELETE FROM app_sessions WHERE digest=%s", (digest(token),))
    response.delete_cookie("session")
    return {"ok": True}


class Account(BaseModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[^\s\x00]+$")


class RoleChange(Account):
    role: Literal["admin", "user"]


class PasswordChange(Account):
    password: SecretStr = Field(min_length=12, max_length=256)


class NewAccount(PasswordChange):
    role: Literal["admin", "user"] = "user"


def initialize_admin():
    """Opt in through deployment settings; never modify an existing account."""
    name = os.getenv("INITIAL_ADMIN_USERNAME")
    password = os.getenv("INITIAL_ADMIN_PASSWORD")
    if name is None and password is None:
        return
    logger = logging.getLogger("uvicorn.error")
    if not os.getenv("DATABASE_URL"):
        raise RuntimeError("自动创建管理员需要 DATABASE_URL")
    try:
        with database() as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtext('app_user_management'))")
            if db.execute("SELECT 1 FROM app_users WHERE role='admin' LIMIT 1").fetchone():
                logger.info("Administrator already exists. Skipping initialization.")
                return
            try:
                account = NewAccount(username=name, password=password, role="admin")
            except ValidationError as exc:
                # Never expose the input values in startup logs.
                invalid = {e["loc"][0] for e in exc.errors(include_input=False)}
                problems = []
                if "username" in invalid:
                    problems.append("INITIAL_ADMIN_USERNAME " + (
                        "未设置或为空" if not name else "需要 1–64 个非空白字符"))
                if "password" in invalid:
                    problems.append("INITIAL_ADMIN_PASSWORD " + (
                        "未设置或为空" if not password else "长度不足 12 个字符" if len(password) < 12
                        else "长度超过 256 个字符"))
                raise RuntimeError("；".join(problems)) from None
            salt, hashed = password_fields(account)
            result = db.execute("""
                INSERT INTO app_users (username, salt, password_hash, role)
                VALUES (%s, %s, %s, 'admin') ON CONFLICT (username) DO NOTHING
            """, (account.username, salt, hashed))
            if not result.rowcount:
                raise RuntimeError("初始化用户名已被占用，请更换 INITIAL_ADMIN_USERNAME")
    except HTTPException as exc:
        raise RuntimeError("初始化管理员失败：" + exc.detail) from None
    logger.info("Initial administrator created. Remove the initial administrator credentials.")


def password_fields(data):
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "服务器繁忙，请稍后重试")
    try:
        salt = secrets.token_bytes(16)
        return salt, derive(data.password.get_secret_value(), salt)
    finally:
        slots.release()


@contextmanager
def administration(request, actor):
    with database() as db:
        # Recheck after serialization so concurrent admins cannot demote each other.
        db.execute("SELECT pg_advisory_xact_lock(hashtext('app_user_management'))")
        valid = db.execute("""
            SELECT 1 FROM app_users JOIN app_sessions USING (username)
            WHERE username=%s AND role='admin' AND digest=%s AND expires_at>now()
            FOR SHARE OF app_users
        """, (actor["username"], digest(request.cookies["session"]))).fetchone()
        if not valid:
            raise HTTPException(401, "请重新登录")
        yield db


@router.get("/users", dependencies=[Depends(admin)])
def users():
    with database() as db:
        return db.execute("SELECT username, role FROM app_users ORDER BY role, username").fetchall()


@router.post("/users", status_code=201)
def create_account(data: NewAccount, request: Request, actor=Depends(admin)):
    salt, hashed = password_fields(data)
    with administration(request, actor) as db:
        result = db.execute("""
            INSERT INTO app_users (username,salt,password_hash,role)
            VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING
        """, (data.username, salt, hashed, data.role))
        if not result.rowcount:
            raise HTTPException(409, "用户名已存在")
    return {"ok": True}


Quota = Annotated[int, Field(strict=True, ge=1, le=2147483647)]


class UserLimits(Account):
    minute: Quota | None
    daily: Quota | None
    monthly: Quota | None


@router.post("/users/limits")
def set_limits(data: UserLimits, request: Request, actor=Depends(admin)):
    with administration(request, actor) as db:
        # Serialize changes with the same account lock used for quota reservations.
        if not db.execute("SELECT 1 FROM app_users WHERE username=%s FOR UPDATE",
                          (data.username,)).fetchone():
            raise HTTPException(404, "账号不存在")
        if data.minute is None and data.daily is None and data.monthly is None:
            db.execute("DELETE FROM ai_user_limits WHERE username=%s", (data.username,))
        else:
            db.execute("""
                INSERT INTO ai_user_limits (username, minute_limit, daily_limit, monthly_limit)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (username) DO UPDATE SET
                    minute_limit=excluded.minute_limit, daily_limit=excluded.daily_limit,
                    monthly_limit=excluded.monthly_limit
            """, (data.username, data.minute, data.daily, data.monthly))
    return {"ok": True}


@router.post("/users/password")
def reset_password(data: PasswordChange, request: Request, actor=Depends(admin)):
    salt, hashed = password_fields(data)
    with administration(request, actor) as db:
        result = db.execute("UPDATE app_users SET salt=%s,password_hash=%s WHERE username=%s",
                            (salt, hashed, data.username))
        if not result.rowcount:
            raise HTTPException(404, "账号不存在")
        db.execute("DELETE FROM app_sessions WHERE username=%s", (data.username,))
    return {"ok": True}


@router.post("/users/role")
def change_role(data: RoleChange, request: Request, actor=Depends(admin)):
    if actor["username"] == data.username:
        raise HTTPException(409, "不能修改自己的角色")
    with administration(request, actor) as db:
        result = db.execute("UPDATE app_users SET role=%s WHERE username=%s", (data.role, data.username))
        if not result.rowcount:
            raise HTTPException(404, "账号不存在")
        db.execute("DELETE FROM app_sessions WHERE username=%s", (data.username,))
    return {"ok": True}


@router.post("/users/remove")
def remove_account(data: Account, request: Request, actor=Depends(admin)):
    if actor["username"] == data.username:
        raise HTTPException(409, "不能删除自己的账号")
    with administration(request, actor) as db:
        if not db.execute("DELETE FROM app_users WHERE username=%s", (data.username,)).rowcount:
            raise HTTPException(404, "账号不存在")
    return {"ok": True}


def manage():
    load_dotenv(Path(__file__).with_name(".env"))
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["create", "reset", "remove"])
    parser.add_argument("username")
    parser.add_argument("--admin", action="store_true")
    args = parser.parse_args()
    name = args.username
    if not 1 <= len(name) <= 64 or any(c.isspace() for c in name):
        parser.error("用户名长度为 1–64，不能包含空白字符")
    if args.action != "remove":
        password = getpass("Password: ")
        if not 12 <= len(password) <= 256 or password != getpass("Confirm password: "):
            parser.error("密码需要 12–256 个字符，且两次输入一致")
        salt = secrets.token_bytes(16)
        hashed = derive(password, salt)
    with database() as db:
        if args.action == "create":
            result = db.execute("INSERT INTO app_users VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                                (name, salt, hashed, "admin" if args.admin else "user"))
            if not result.rowcount:
                parser.error("用户名已存在")
        elif args.action == "reset":
            result = db.execute("UPDATE app_users SET salt=%s,password_hash=%s WHERE username=%s",
                                (salt, hashed, name))
            db.execute("DELETE FROM app_sessions WHERE username=%s", (name,))
        else:
            result = db.execute("DELETE FROM app_users WHERE username=%s", (name,))
        if not result.rowcount:
            parser.error("用户不存在")
    print("OK")


if __name__ == "__main__":
    manage()
