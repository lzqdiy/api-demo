from pathlib import Path

import os
from functools import lru_cache
from uuid import UUID, uuid4

import psycopg
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, StrictInt
from psycopg.rows import dict_row
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

load_dotenv(Path(__file__).with_name(".env"))
app = FastAPI()

web = Path(__file__).parent / "front-demo" / "dist"
if (web / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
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


def query(sql, params):
    url = os.getenv("DATABASE_URL")
    if not url:
        raise HTTPException(503, "Database not configured")
    try:
        initialize(url)
        with psycopg.connect(url, connect_timeout=4, row_factory=dict_row) as conn:
            return conn.execute(sql, params).fetchone()
    except psycopg.Error:
        raise HTTPException(503, "Calculation storage unavailable") from None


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
